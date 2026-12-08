"""공통 난수로 시나리오를 실행하고 월별 Parquet과 요약 CSV를 저장한다."""

import argparse
import csv
import hashlib
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from yaml import YAMLError

from sim.engine import Scenario, simulate
from sim.schema import load_inputs


SCENARIOS = tuple(Scenario(capital, salary) for capital in (50_000_000, 100_000_000, 300_000_000)
                  for salary in 'ABC')


def idea_index(idea_id):
    value = str(idea_id)
    if value.isdecimal() and int(value) < 2**52:
        return int(value)
    stable = hashlib.blake2b(value.encode('utf-8'), digest_size=8).digest()
    return 2**52 + (int.from_bytes(stable, 'big') % 2**52)


def idea_paths(selection, shortlist, cards_dir):
    if selection == 'shortlist':
        with shortlist.open(encoding='utf-8-sig', newline='') as stream:
            ids = [row['id'] for row in csv.DictReader(stream)]
        return [cards_dir / f'{idea_id}.yaml' for idea_id in ids]
    if selection == 'all':
        return sorted(cards_dir.glob('*.yaml'))
    return [Path(value) if value.endswith(('.yaml', '.yml')) else cards_dir / f'{value}.yaml'
            for value in selection.split(',')]


def run_metrics(rows, months, starting_cash):
    simulation_end = rows[-1]
    months = min(18, months)
    rows = rows[:months]
    end = rows[-1]
    streak = 0
    breakeven = False
    for row in rows:
        streak = streak + 1 if row['operating_profit'] >= 0 else 0
        breakeven |= streak >= 3
    burn = -float(np.mean([row['net_cash_flow'] for row in rows[-3:]]))
    survived = end['month'] == months and end['cash'] > 0
    values = dict(survived=survived, breakeven=breakeven, cash_end=end['cash'],
                  simulation_end_cash=simulation_end['cash'],
                  simulation_end_mrr=0 if simulation_end['failed'] else simulation_end['mrr'],
                  min_cash=min(starting_cash, *(row['cash'] for row in rows)),
                  first_revenue=next((row['month'] for row in rows if row['collections'] > 0), None),
                  mrr_end=end['mrr'] if end['month'] == months and not end['failed'] else 0,
                  customers_end=end['customers'] if end['month'] == months and not end['failed'] else 0,
                  failure_cause=end['failure_cause'], pressure=sum(row['capacity_pressure'] for row in rows),
                  observed_months=len(rows), runway=(end['cash'] / burn if burn > 0 else math.inf) if survived else 0)
    for month in (12, 18):
        row = rows[month - 1] if len(rows) >= month else None
        for metric in ('mrr', 'one_time_revenue'):
            values[f'{metric}_{month}'] = None if month > months else row[metric] if row and not row['failed'] else 0
    return values


def percentiles(summary, label, values):
    observed = [value for value in values if value is not None]
    result = np.percentile(observed, [10, 50, 90]) if observed else (None, None, None)
    summary.update({f'{label}_p{q}': value for q, value in zip((10, 50, 90), result)})


def summarize(card, scenario, policy, metrics, months):
    worst = sorted(metrics, key=lambda row: row['min_cash'])[:math.ceil(len(metrics) * 0.1)]
    cause = Counter(row['failure_cause'] for row in worst if row['failure_cause'])
    runways = sorted(row['runway'] for row in metrics)
    middle = len(runways) // 2
    median_runway = runways[middle] if len(runways) % 2 else (runways[middle - 1] + runways[middle]) / 2
    summary = dict(id=card.id, name=card.name, scenario=scenario.key, capital_krw=scenario.capital,
                   salary=scenario.salary, policy=policy, reps=len(metrics), months=months, score_months=min(18, months),
                   survival_prob=np.mean([row['survived'] for row in metrics]),
                   breakeven_prob=np.mean([row['breakeven'] for row in metrics]),
                   first_revenue_prob=np.mean([row['first_revenue'] is not None for row in metrics]),
                   min_cash_p10=np.percentile([row['min_cash'] for row in metrics], 10),
                   runway_months_p50=median_runway,
                   worst_mean_cash_end=np.mean([row['cash_end'] for row in worst]),
                   worst_mean_mrr_end=np.mean([row['mrr_end'] for row in worst]),
                   worst_mean_customers_end=np.mean([row['customers_end'] for row in worst]),
                   worst_failure_cause=cause.most_common(1)[0][0] if cause else '',
                   capacity_pressure_rate=sum(row['pressure'] for row in metrics) /
                   sum(row['observed_months'] for row in metrics),
                   execution_difficulty=None)
    for key in ('first_revenue', 'mrr_12', 'mrr_18', 'one_time_revenue_12', 'one_time_revenue_18',
                'mrr_end', 'simulation_end_cash', 'simulation_end_mrr'):
        percentiles(summary, key, (result[key] for result in metrics))
    return summary


def score(summaries):
    for scenario in {row['scenario'] for row in summaries}:
        scenario_rows = [row for row in summaries if row['scenario'] == scenario]
        for idea_id in {row['id'] for row in scenario_rows}:
            pair = [row for row in scenario_rows if row['id'] == idea_id]
            if len(pair) == 2:
                difference = abs(pair[0]['mrr_end_p50'] - pair[1]['mrr_end_p50'])
                for row in pair:
                    row['execution_difficulty'] = difference
        for policy in {row['policy'] for row in scenario_rows}:
            rows = [row for row in scenario_rows if row['policy'] == policy]
            values = np.array([
                (math.log1p(row['mrr_end_p50']),
                 -(row['first_revenue_p50'] or row['score_months'] + 1), row['min_cash_p10'])
                for row in rows
            ])
            width = np.ptp(values, axis=0)
            normalized = np.divide(values - values.min(axis=0), width,
                                   out=np.full_like(values, 0.5), where=width != 0)
            for row, (mrr, revenue, worst) in zip(rows, normalized):
                row['sim_score'] = 100 * (0.30 * row['survival_prob'] + 0.25 * mrr +
                                          0.15 * row['breakeven_prob'] + 0.15 * revenue + 0.15 * worst)


def run_batch(card, personas, book, scenarios, policy, reps, args):
    results = {scenario: [] for scenario in scenarios}
    index = idea_index(card.id)

    def extend(scenario, count):
        directory = args.runs_dir / str(card.id) / scenario.key
        if policy == 'playbook':
            directory /= 'playbook'
        directory.mkdir(parents=True, exist_ok=True)
        metrics = results[scenario]
        for rep in range(len(metrics), count):
            seed = 1000 * index + rep
            rows = simulate(card, scenario, seed, common_seed=rep, months=args.months,
                            personas=personas, playbook=book if policy == 'playbook' else None,
                            grants_enabled=not args.no_grants)
            context = dict(id=str(card.id), scenario=scenario.key, policy=policy, rep=rep, seed=seed,
                           grants_enabled=not args.no_grants, months=args.months)
            table = pa.Table.from_pylist([context | row for row in rows])
            path = directory / f'run_{rep}.parquet'
            temporary = path.with_suffix('.tmp')
            pq.write_table(table, temporary)
            temporary.replace(path)
            metrics.append(run_metrics(rows, args.months, scenario.capital))

    for scenario in scenarios:
        extend(scenario, reps)
    gaps = {}
    if policy == 'rule' and reps == 50:
        for scenario, metrics in results.items():
            rate30 = sum(row['survived'] for row in metrics[:30]) / 30
            rate50 = sum(row['survived'] for row in metrics) / 50
            gaps[scenario] = abs(rate30 - rate50)
        if max(gaps.values()) > 0.03 + 1e-12:
            for scenario in scenarios:
                extend(scenario, 100)
    return [summarize(card, scenario, policy, metrics, args.months) |
            {'convergence_gap_30_50': gaps.get(scenario), 'grants_enabled': not args.no_grants}
            for scenario, metrics in results.items()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ideas', default='shortlist', help='shortlist, all, 또는 쉼표로 구분한 카드 ID·경로')
    parser.add_argument('--shortlist', type=Path, default=Path('stage1/shortlist.csv'))
    parser.add_argument('--cards-dir', type=Path, default=Path('sim/ideas'))
    parser.add_argument('--assets-dir', type=Path)
    parser.add_argument('--scenarios', default='all', help='all 또는 쉼표로 구분한 시나리오 (예: 100000000_A)')
    parser.add_argument('--policy', choices=('rule', 'playbook', 'both'), default='rule')
    parser.add_argument('--reps', type=int, help='기본 반복 수는 규칙 정책 50회, 플레이북 단독 실행 10회')
    parser.add_argument('--playbook-reps', type=int, default=10, help='--policy both에서 플레이북 반복 수')
    parser.add_argument('--months', type=int, default=18)
    parser.add_argument('--no-grants', action='store_true')
    parser.add_argument('--runs-dir', type=Path, default=Path('stage3/runs'),
                        help='Parquet 저장 경로. 현재 요약의 reps는 run_0부터 읽을 파일 수')
    parser.add_argument('--summary', type=Path, default=Path('stage3/summary.csv'))
    args = parser.parse_args(argv)
    if args.reps is None:
        args.reps = 10 if args.policy == 'playbook' else 50
    if not (1 <= args.reps <= 1000 and 1 <= args.playbook_reps <= 1000 and args.months >= 1):
        parser.error('반복 수는 1~1000, 기간은 1개월 이상이어야 합니다')
    try:
        known = {scenario.key: scenario for scenario in SCENARIOS}
        scenarios = SCENARIOS if args.scenarios == 'all' else tuple(
            known[key] for key in dict.fromkeys(args.scenarios.split(',')))
        bundles = [load_inputs(path, args.assets_dir)
                   for path in idea_paths(args.ideas, args.shortlist, args.cards_dir)]
        ids = [str(card.id) for card, _, _ in bundles]
        if not ids or len(set(ids)) != len(ids):
            raise ValueError('카드가 없거나 카드 ID가 중복됩니다')
        if args.policy != 'rule' and any(book is None for _, _, book in bundles):
            raise ValueError('플레이북이 없는 카드: ' + ', '.join(str(card.id) for card, _, book in bundles if book is None))
        summary = []
        for card, personas, book in bundles:
            if args.policy in {'rule', 'both'}:
                summary.extend(run_batch(card, personas, book, scenarios, 'rule', args.reps, args))
            if args.policy in {'playbook', 'both'}:
                reps = args.playbook_reps if args.policy == 'both' else args.reps
                summary.extend(run_batch(card, personas, book, scenarios, 'playbook', reps, args))
        score(summary)
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.summary.with_suffix('.tmp')
        with temporary.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(summary[0]))
            writer.writeheader()
            writer.writerows(summary)
        temporary.replace(args.summary)
    except (OSError, ValueError, KeyError, YAMLError) as error:
        print(f'시뮬레이션 실행 실패: {error}', file=sys.stderr)
        return 1
    print(f'{len(summary)}개 시나리오·정책 요약 저장: {args.summary}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
