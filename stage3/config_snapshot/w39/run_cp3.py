"""CP3의 보정 실행, 민감도와 입력 스냅샷을 재생성한다."""

import csv
import hashlib
import json
import shutil
import subprocess
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from sim.engine import simulate
from sim.policy_check import MONTHS, POLICIES, SHOCKS
from sim.run import SCENARIOS, idea_index, run_metrics, score, summarize
from sim.schema import load_inputs, read_yaml


STAGE = Path('stage3')
SNAPSHOT = STAGE / 'config_snapshot' / 'w39'
CARDS = Path('sim/ideas_calibrated')
RUNS = STAGE / 'runs' / 'calibrated'
PLAN = '../plan/execution_plan.md'
FACTORS = (0.3, 0.5, 0.7)
MULTIPLIERS = (0.7, 1.3)
STEPS = {'conversion_calibration': '전환계수', 'price': '표시 가격',
         'cac': 'CAC', 'churn': '월 이탈률', 'mvp': 'MVP 기간'}
CAUSES = {'weak_demand': '수요 부족', 'collection_delay': '대금 회수 지연',
          'churn': '이탈 폭증', 'competitor_price_cut': '경쟁사 가격 인하',
          'platform_entry': '플랫폼 진입', 'channel_cost': '채널 비용',
          'grant_rejected': '지원금 탈락', 'team_burnout': '팀 번아웃',
          'regulation': '규제'}
BENCHMARKS = {
    'ChartMogul SaaS 전환 조사': 'https://chartmogul.com/ko/reports/saas-conversion-report/',
    'RevenueCat 앱 구독 코호트': 'https://www.revenuecat.com/state-of-subscription-apps',
    'Plan AI 온보딩 프로젝트': 'https://www.plan-ai.co.kr/cases/saas-onboarding-acceleration',
}


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def write_yaml(path, data):
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding='utf-8')


def prepare(ids):
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    cards = SNAPSHOT / 'ideas_calibrated'
    cards.mkdir(exist_ok=True)
    CARDS.mkdir(exist_ok=True)
    for folder in ('playbooks', 'params', 'personas'):
        (SNAPSHOT / folder).mkdir(exist_ok=True)
    params = Path('sim/params/korea_env.yaml')
    shutil.copyfile(params, SNAPSHOT / 'params' / params.name)
    adjustments = {}
    for idea in ids:
        card = read_yaml(Path('sim/ideas') / f'{idea}.yaml')
        panel_path = STAGE / 'panel' / f'{idea}.json'
        if panel_path.exists():
            panel = json.loads(panel_path.read_text(encoding='utf-8-sig'))
            adjustment = panel['adjustment']
            old = card['conversion_calibration']
            new = old
            if adjustment['required']:
                assert adjustment['parameter'] == 'conversion_calibration'
                assert old == adjustment.get('old_value', adjustment.get('current'))
                new = adjustment.get('new_value', adjustment.get('proposed'))
                assert new is not None
                card['conversion_calibration'] = new
                source = f'https://github.com/oni-nick/startup-survival-sim/blob/{commit}/{panel_path.as_posix()}'
                note = f'추정. 합성 고객 패널이 제안한 값. {source}'
                if isinstance(card['sources'], dict):
                    card['sources']['conversion_calibration_w39'] = note
                else:
                    card['sources'].append(note)
            adjustments[idea] = dict(old=old, new=new, ratio=panel['ratio'])
        target = CARDS / f'{idea}.yaml'
        write_yaml(target, card)
        shutil.copyfile(target, cards / target.name)
        for folder, suffix in (('playbooks', 'yaml'), ('personas', 'jsonl')):
            source = Path('sim') / folder / f'{idea}.{suffix}'
            shutil.copyfile(source, SNAPSHOT / folder / source.name)
    assert len(adjustments) == 10
    (SNAPSHOT / 'git_commit.txt').write_text(commit + '\n', encoding='utf-8')
    write_yaml(SNAPSHOT / 'execution.yaml', dict(
        code_git_commit=commit, ids=ids, scenarios=[scenario.key for scenario in SCENARIOS],
        months=MONTHS, policy_reps=dict(rule=50, playbook=10, oracle=10),
        convergence=dict(prefixes=[30, 50], threshold=0.03, expanded=100),
        shocks=[asdict(shock) for shock in SHOCKS], grants_enabled=True, pivot_allowed=True,
        seed='1000 * sim.run.idea_index(id) + rep', common_seed='rep (0부터 시작)',
        calibration_grid=dict(values=list(FACTORS), reps=50, scope='전체 후보·시나리오, 규칙 정책'),
        sensitivity=dict(multipliers=list(MULTIPLIERS), variables=list(STEPS),
                         scope='보정 후 상위 후보, 규칙 정책 기준 실행과 같은 시드·반복'),
        adjustments=adjustments, benchmark_urls=BENCHMARKS,
        input_sha256={path.relative_to(SNAPSHOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                      for folder in ('ideas_calibrated', 'params', 'personas', 'playbooks')
                      for path in sorted((SNAPSHOT / folder).iterdir()) if path.is_file()},
        reproduction_command=r'.venv\Scripts\python.exe -m stage3.config_snapshot.w39.run_cp3',
        runs_dir=RUNS.as_posix()))
    return adjustments


def collect(bundle, scenario, policy, start, stop, directory=None, shocks=SHOCKS):
    card, personas, book = bundle
    index = idea_index(card.id)
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)
    metrics = []
    for rep in range(start, stop):
        seed = 1000 * index + rep
        log = simulate(card, scenario, seed, common_seed=rep, months=MONTHS,
                       personas=personas, playbook=book, policy=policy, shocks=shocks)
        metrics.append(run_metrics(log, MONTHS, scenario.capital))
        if directory is not None:
            context = dict(id=str(card.id), scenario=scenario.key, policy=policy, rep=rep,
                           seed=seed, common_seed=rep, grants_enabled=True, months=MONTHS)
            target = directory / f'run_{rep}.parquet'
            temporary = target.with_suffix('.tmp')
            pq.write_table(pa.Table.from_pylist([context | row for row in log]), temporary)
            temporary.replace(target)
    return metrics


def batch(bundle, policy, count, *, base=False):
    card = bundle[0]
    results = {}
    gaps = {}
    for scenario in SCENARIOS:
        directory = RUNS / str(card.id) / scenario.key / policy if base else None
        reps = count[scenario.key] if isinstance(count, dict) else count
        results[scenario] = collect(bundle, scenario, policy, 0, reps, directory)
        if base and policy == 'rule':
            metrics = results[scenario]
            gaps[scenario] = abs(sum(row['survived'] for row in metrics[:30]) / 30 -
                                 sum(row['survived'] for row in metrics) / 50)
    if gaps and max(gaps.values()) > 0.03 + 1e-12:
        for scenario, metrics in results.items():
            directory = RUNS / str(card.id) / scenario.key / policy
            metrics.extend(collect(bundle, scenario, policy, 50, 100, directory))
    return results, gaps


def aggregate(card, policy, results, gaps=None):
    return [summarize(card, scenario, policy, metrics, MONTHS) | dict(
        convergence_gap_30_50=(gaps or {}).get(scenario), grants_enabled=True,
        conversion_calibration=card.conversion_calibration)
            for scenario, metrics in results.items()]


def variant(bundle, field, multiplier):
    card, people, book = bundle
    if field == 'conversion_calibration':
        changes = {field: min(1, card.conversion_calibration * multiplier)}
    elif field == 'price':
        changes = {'pricing': card.pricing.model_copy(update={
            'price_krw_month': card.pricing.price_krw_month * multiplier})}
    elif field == 'cac':
        changes = {'channels': [channel.model_copy(update={
            'cac_krw': tuple(value * multiplier for value in channel.cac_krw)})
            for channel in card.channels]}
    elif field == 'churn':
        changes = {'monthly_churn': tuple(min(1, value * multiplier) for value in card.monthly_churn)}
    else:
        assert field == 'mvp'
        changes = {'mvp_months': tuple(value * multiplier for value in card.mvp_months)}
    return card.model_copy(update=changes), people, book


def ranking(rows):
    values = {}
    for row in rows:
        values.setdefault(str(row['id']), []).append(float(row['sim_score']))
    means = {idea: float(np.mean(scores)) for idea, scores in values.items()}
    ordered = sorted(means, key=lambda idea: (-means[idea], idea))
    return means, {idea: position for position, idea in enumerate(ordered, 1)}


def sensitivity(bundles, primary, means, ranks):
    output = []
    for idea in sorted(ranks, key=ranks.get)[:5]:
        original = [row for row in primary if str(row['id']) == idea]
        counts = {row['scenario']: row['reps'] for row in original}
        for field in STEPS:
            for multiplier in MULTIPLIERS:
                modified = variant(bundles[idea], field, multiplier)
                runs, _ = batch(modified, 'rule', counts)
                tested = aggregate(modified[0], 'rule', runs)
                comparison = [row.copy() for row in primary if str(row['id']) != idea] + tested
                score(comparison)
                updated, positions = ranking(comparison)
                flips = [other for other in sorted(ranks, key=ranks.get) if other != idea and
                         (means[idea] - means[other] > 1e-9 and updated[idea] - updated[other] < -1e-9 or
                          means[idea] - means[other] < -1e-9 and updated[idea] - updated[other] > 1e-9)]
                output.append(dict(id=idea, parameter=field, multiplier=multiplier, base_rank=ranks[idea],
                                   rank=positions[idea], base_sim_mean=means[idea], sim_mean=updated[idea],
                                   delta_sim=updated[idea] - means[idea], flips=' '.join(flips),
                                   delta_survival_pp=100 * (average(tested, 'survival_prob') -
                                                           average(original, 'survival_prob')),
                                   delta_mrr_mean_median_krw=average(tested, 'mrr_18_p50') -
                                   average(original, 'mrr_18_p50')))
        print(f'민감도 완료: {idea}', flush=True)
    return output


def average(rows, label):
    return float(np.mean([float(row[label]) for row in rows]))


def markdown(header, rows):
    return '\n'.join(['| ' + ' | '.join(header) + ' |',
                      '| ' + ' | '.join('---' for _ in header) + ' |',
                      *['| ' + ' | '.join(str(cell).replace('|', '\\|') for cell in row) + ' |'
                        for row in rows]])


def mrr(row, month):
    return ' / '.join(f"{row[f'mrr_{month}_p{q}'] / 10000:,.1f}" for q in (10, 50, 90))


def bars(value):
    cells = round(value * 10)
    return f'{value:.0%} `{"█" * cells}{"░" * (10 - cells)}`'


def main():
    previous = [row for row in read_csv(STAGE / 'summary_v1.csv') if row['policy'] == 'rule']
    ids = list(dict.fromkeys(row['id'] for row in previous))
    assert len(ids) == 30 and len(previous) == len(ids) * len(SCENARIOS)
    adjustments = prepare(ids)
    bundles = {idea: load_inputs(SNAPSHOT / 'ideas_calibrated' / f'{idea}.yaml', SNAPSHOT) for idea in ids}
    assert all(book is not None for _, _, book in bundles.values())
    rows, failure_rows, policy_pairs = [], [], []
    for idea, bundle in bundles.items():
        by_policy = {}
        for policy in POLICIES:
            results, gaps = batch(bundle, policy, 50 if policy == 'rule' else 10, base=True)
            by_policy[policy] = results
            rows.extend(aggregate(bundle[0], policy, results, gaps))
            for scenario, metrics in results.items():
                counts = Counter(row['failure_cause'] for row in metrics if row['failure_cause'])
                failure_rows.extend(dict(id=idea, scenario=scenario.key, policy=policy, cause=cause, count=count)
                                    for cause, count in sorted(counts.items()))
        for scenario in SCENARIOS:
            paired = {policy: results[scenario][:10] for policy, results in by_policy.items()}
            for stronger, baseline in (('oracle', 'playbook'), ('playbook', 'rule')):
                pairs = list(zip(paired[stronger], paired[baseline]))
                losses = [(high, low) for high, low in pairs if not high['survived'] and low['survived']]
                policy_pairs.append(dict(
                    id=idea, scenario=scenario.key, stronger=stronger, baseline=baseline,
                    delta_survivors=sum(high['survived'] - low['survived'] for high, low in pairs),
                    lower_only_survives=len(losses)))
        print(f'기준 실행 완료: {idea}', flush=True)
    score(rows)
    for idea in ids:
        for scenario in SCENARIOS:
            group = [row for row in rows if str(row['id']) == idea and row['scenario'] == scenario.key]
            end = {row['policy']: row['mrr_end_p50'] for row in group}
            for row in group:
                row['execution_difficulty'] = abs(end['playbook'] - end['rule'])
                row['rule_to_oracle_mrr_ratio'] = end['rule'] / end['oracle'] if end['oracle'] else None
    primary = [row for row in rows if row['policy'] == 'rule']
    means, ranks = ranking(primary)
    for row in rows:
        row['rule_rank_9_scenarios'] = ranks[str(row['id'])]
    write_csv(RUNS / 'base_results.csv', rows)
    write_csv(SNAPSHOT / 'failure_counts.csv', failure_rows)
    write_csv(SNAPSHOT / 'policy_paired.csv', policy_pairs)
    grid = []
    for factor in FACTORS:
        factor_rows = []
        for card, people, book in bundles.values():
            modified = card.model_copy(update={'conversion_calibration': factor})
            results, _ = batch((modified, people, book), 'rule', 50)
            factor_rows.extend(aggregate(modified, 'rule', results))
        score(factor_rows)
        _, factor_ranks = ranking(factor_rows)
        grid.extend(row | {'rule_rank_9_scenarios': factor_ranks[str(row['id'])]} for row in factor_rows)
        print(f'공통 계수 완료: {factor}', flush=True)
    write_csv(SNAPSHOT / 'calibration_grid.csv', grid)
    changes = sensitivity(bundles, primary, means, ranks)
    write_csv(SNAPSHOT / 'sensitivity.csv', changes)
    from stage3.config_snapshot.w39.report_cp3 import write_report

    write_report(rows, previous, grid, changes, failure_rows, policy_pairs, adjustments)
    write_csv(STAGE / 'summary.csv', rows)


if __name__ == '__main__':
    main()


