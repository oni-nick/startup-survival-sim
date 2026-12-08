"""실행 단위 부트스트랩과 팀 정보 반영 전 순위. 실행은 python -m analysis.bootstrap."""

import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from sim.run import run_metrics


BASE_WEIGHTS = (0.30, 0.25, 0.15, 0.15, 0.15)
NEUTRAL = 0.5
QUANTILES = (10, 50, 90)
PERCENTILE_METRICS = (
    'first_revenue', 'mrr_12', 'mrr_18', 'one_time_revenue_12', 'one_time_revenue_18',
    'mrr_end', 'simulation_end_cash', 'simulation_end_mrr',
)
RUN_COLUMNS = (
    'month', 'cash', 'failed', 'failure_cause', 'operating_profit', 'net_cash_flow',
    'collections', 'capacity_pressure', 'mrr', 'customers', 'one_time_revenue',
)


def draw_indices(sizes, draws, seed):
    """같은 반복 번호는 같은 블록에서 재표집한다. 첫 행은 관측 표본이다."""
    rng = np.random.default_rng(seed)
    indices = {}
    start = 0
    blocks = []
    for size in sorted(set(sizes)):
        block = rng.integers(start, size, size=(draws + 1, size - start))
        block[0] = np.arange(start, size)
        blocks.append(block)
        indices[size] = np.concatenate(blocks, axis=1)
        start = size
    return indices


def confidence_interval(samples):
    """유효한 반복의 95% 백분위 구간. 무소진 런웨이의 무한대를 보존한다."""
    samples = np.asarray(samples)
    valid = samples[~np.isnan(samples)]
    return tuple(np.percentile(valid, [2.5, 97.5], method='inverted_cdf')) if valid.size else (np.nan, np.nan)


def overlapping_ids(intervals):
    """끝점이 닿는 경우를 포함해 구간이 직접 겹치는 아이디어를 반환한다."""
    return {
        key: [other for other, (left, right) in intervals.items()
              if other != key and lo <= right and left <= hi]
        for key, (lo, hi) in intervals.items()
    }


def read_runs(row, runs_dir):
    directory = runs_dir / row.id / row.scenario
    if row.policy != 'rule':
        directory /= row.policy
    return [
        run_metrics(pq.ParquetFile(directory / f'run_{rep}.parquet')
                    .read(columns=RUN_COLUMNS, use_threads=False).to_pylist(), row.months, row.capital_krw)
        for rep in range(row.reps)
    ]


def sample_percentiles(values):
    if not np.isnan(values).any():
        return np.percentile(values, QUANTILES, axis=1)
    observed = (~np.isnan(values)).sum(axis=1)
    ordered = np.sort(values, axis=1)
    positions = np.maximum(observed - 1, 0) * (np.asarray(QUANTILES)[:, None] / 100)
    lower = ordered[np.arange(len(ordered)), np.floor(positions).astype(int)]
    upper = ordered[np.arange(len(ordered)), np.ceil(positions).astype(int)]
    return lower + (positions % 1) * (upper - lower)


def metric_samples(runs, indices, convergence_indices=None):
    """W28 지표를 실행 표본마다 재계산한다. 첫 값은 관측 추정치다."""
    columns = pd.DataFrame(runs)

    def sample(key):
        return columns[key].to_numpy(dtype=float)[indices]

    min_cash = sample('min_cash')
    worst_count = math.ceil(len(runs) / 10)
    order = np.argsort(min_cash, axis=1, kind='stable')[:, :worst_count]
    worst_indices = np.take_along_axis(indices, order, axis=1)
    worst_causes = columns['failure_cause'].fillna('').to_numpy()[worst_indices]
    cause_counts = {
        cause: (worst_causes == cause).sum(axis=1) for cause in sorted(set(worst_causes.ravel()) - {''})
    }
    runway = np.sort(sample('runway'), axis=1)
    middle = len(runs) // 2
    metrics = {
        'survival_prob': sample('survived').mean(axis=1),
        'breakeven_prob': sample('breakeven').mean(axis=1),
        'first_revenue_prob': np.isfinite(sample('first_revenue')).mean(axis=1),
        'min_cash_p10': np.percentile(min_cash, 10, axis=1),
        'runway_months_p50': (runway[:, (len(runs) - 1) // 2] + runway[:, middle]) / 2,
        'capacity_pressure_rate': sample('pressure').sum(axis=1) / sample('observed_months').sum(axis=1),
    }
    for key in ('cash_end', 'mrr_end', 'customers_end'):
        metrics[f'worst_mean_{key}'] = columns[key].to_numpy()[worst_indices].mean(axis=1)
    for key in PERCENTILE_METRICS:
        values = sample_percentiles(sample(key))
        metrics.update({f'{key}_p{q}': values[i] for i, q in enumerate(QUANTILES)})
    if convergence_indices is not None:
        survival = columns['survived'].to_numpy()[convergence_indices]
        metrics['convergence_gap_30_50'] = abs(survival[:, :30].mean(axis=1) - survival.mean(axis=1))
    return metrics, cause_counts, worst_count


def score_samples(metrics, score_months, weights=BASE_WEIGHTS):
    """같은 시나리오의 아이디어를 관측치와 각 재표집에서 다시 정규화한다."""
    revenue = np.where(np.isnan(metrics['first_revenue_p50']),
                       score_months + 1, metrics['first_revenue_p50'])
    values = np.array([np.log1p(metrics['mrr_end_p50']), -revenue, metrics['min_cash_p10']])
    lo = values.min(axis=1, keepdims=True)
    width = values.max(axis=1, keepdims=True) - lo
    mrr, first, worst = np.divide(values - lo, width, out=np.full_like(values, NEUTRAL), where=width != 0)
    components = (metrics['survival_prob'], mrr, metrics['breakeven_prob'], first, worst)
    return 100 * sum(weight * value for weight, value in zip(weights, components, strict=True))


def resilience_samples(summary, draws, rng):
    """공격별 주변 생존 집계에서 생존 겹침을 최소로 가정해 하락폭을 재표집한다."""
    scores = []
    # 같은 반복을 쓴 공격 간 공분산이 미기록이므로 하락폭이 함께 움직이도록 가정한다.
    uniform = rng.random((draws, int(summary['reps'].max())))
    for row in summary.itertuples(index=False):
        overlap = max(0, row.survivors_before + row.survivors_after - row.reps)
        lost, gained = row.survivors_before - overlap, row.survivors_after - overlap
        u = uniform[:, :row.reps]
        differences = (u < lost / row.reps).mean(axis=1) - (u >= 1 - gained / row.reps).mean(axis=1)
        scores.append(1 - np.maximum(0, np.r_[(lost - gained) / row.reps, differences]))
    return np.mean(scores, axis=0)


def option_samples(allowed, forbidden, draws, rng):
    """같은 순서의 피벗 허용·금지 생존 벡터를 받아 생존율 차이를 0~1로 환산한다."""
    allowed, forbidden = np.asarray(allowed, dtype=float), np.asarray(forbidden, dtype=float)
    if allowed.ndim != 1 or not len(allowed) or allowed.shape != forbidden.shape:
        raise ValueError('피벗 허용·금지의 생존 표본은 같은 길이의 벡터여야 합니다.')
    delta = allowed - forbidden
    indices = rng.integers(len(delta), size=(draws, len(delta)))
    return (1 + np.r_[delta.mean(), delta[indices].mean(axis=1)]) / 2


def add_estimate(row, field, point_and_draws):
    row[field] = point_and_draws[0]
    row[f'{field}_ci_low'], row[f'{field}_ci_high'] = confidence_interval(point_and_draws[1:])


def bootstrap_ranking(summary, runs_dir, *, redteam=None, acquirers=None, pivot_pairs=None,
                      draws=2000, seed=66, weights=BASE_WEIGHTS):
    """시나리오를 고른 요약과 로그에서 순위 및 id별 Sim 표본(첫 값은 관측치)을 반환한다."""
    if draws < 1:
        raise ValueError('부트스트랩 반복 수는 양수여야 합니다.')
    summary = summary.copy()
    summary['id'] = summary['id'].astype(str)
    rules = summary.loc[summary.policy == 'rule'].sort_values(['scenario', 'id'])
    if rules.empty or rules.duplicated(['id', 'scenario']).any():
        raise ValueError('아이디어·시나리오마다 규칙 정책 요약이 한 행 있어야 합니다.')
    if rules.groupby('scenario')['id'].apply(tuple).nunique() != 1:
        raise ValueError('모든 시나리오에 같은 아이디어 집합이 있어야 합니다.')
    others = (summary.loc[summary.policy.isin(['playbook', 'llm'])].sort_values('policy')
              .drop_duplicates(['id', 'scenario']).set_index(['id', 'scenario'], drop=False))
    indices = draw_indices(summary.reps, draws, seed)
    convergence_indices = draw_indices([30, 50], draws, seed + 1)[50]
    rng = np.random.default_rng(seed + 2)
    by_idea = {idea: [] for idea in sorted(rules.id.unique())}
    runs_dir = Path(runs_dir)
    for _, scenario in rules.groupby('scenario'):
        results = []
        for row in scenario.itertuples(index=False):
            convergence = convergence_indices if pd.notna(getattr(row, 'convergence_gap_30_50', np.nan)) else None
            metrics, causes, worst_count = metric_samples(
                read_runs(row, runs_dir), indices[row.reps], convergence)
            key = (row.id, row.scenario)
            if key in others.index:
                compared = others.loc[key]
                comparison_runs = read_runs(compared, runs_dir)
                comparison_mrr = np.asarray([run['mrr_end'] for run in comparison_runs])
                metrics['execution_difficulty'] = abs(
                    metrics['mrr_end_p50'] - np.median(comparison_mrr[indices[compared.reps]], axis=1))
            results.append((row, metrics, causes, worst_count))
        fields = ('survival_prob', 'breakeven_prob', 'mrr_end_p50', 'first_revenue_p50', 'min_cash_p10')
        scores = score_samples({field: np.stack([result[1][field] for result in results]) for field in fields},
                               np.array([row.score_months for row in scenario.itertuples()])[:, None], weights)
        for (row, metrics, causes, worst_count), score in zip(results, scores, strict=True):
            metrics['base_sim_score'] = score
            by_idea[row.id].append((row, metrics, causes, worst_count))

    score_draws = {}
    ranking = []
    for idea, results in by_idea.items():
        row = {'id': idea, 'name': results[0][0].name, 'scenario_count': len(results),
               'rule_runs': sum(item.reps for item, _, _, _ in results)}
        metrics = {}
        for field in sorted(set().union(*(data.keys() for _, data, _, _ in results))):
            values = np.stack([data.get(field, np.full(draws + 1, np.nan)) for _, data, _, _ in results])
            available = (~np.isnan(values)).sum(axis=0)
            metrics[field] = np.divide(np.nansum(values, axis=0), available,
                                       out=np.full(draws + 1, np.nan), where=available > 0)
        cause_names = sorted(set().union(*(causes.keys() for _, _, causes, _ in results)))
        counts = {cause: sum(causes.get(cause, np.zeros(draws + 1)) for _, _, causes, _ in results)
                  for cause in cause_names}
        leading = max(counts, key=lambda cause: counts[cause][0], default='')
        row['worst_failure_cause'] = leading if leading and counts[leading][0] > 0 else ''
        if row['worst_failure_cause']:
            metrics['worst_failure_cause_rate'] = counts[leading] / sum(count for _, _, _, count in results)

        attacks = None if redteam is None else redteam.loc[redteam.id.astype(str) == idea]
        interest = None if acquirers is None else acquirers.loc[acquirers.id.astype(str) == idea, 'interest'].max()
        has_attacks = attacks is not None and not attacks.empty
        has_pivot = pivot_pairs is not None and idea in pivot_pairs
        has_interest = pd.notna(interest)
        extensions = {
            'resilience': (resilience_samples(attacks, draws, rng) if has_attacks else
                           np.full(draws + 1, NEUTRAL)),
            'option_value': (option_samples(*pivot_pairs[idea], draws, rng) if has_pivot else
                             np.full(draws + 1, NEUTRAL)),
            'acquisition_appeal': np.full(draws + 1, interest / 5 if has_interest else NEUTRAL),
        }
        row['resilience_note_ko'] = ('추정, 공격별 생존 집계로 재표집' if has_attacks else '공격 자료 누락, 중립값')
        row['option_value_note_ko'] = ('짝지은 생존 로그' if has_pivot else '피벗 허용·금지 짝 자료 누락, 중립값')
        row['acquisition_appeal_note_ko'] = (
            '고정 평가, 시뮬레이션 재표집만 반영' if has_interest else '인수자 평가 누락, 중립값')
        score_draws[idea] = (
            0.75 * metrics['base_sim_score'] + 100 * (0.10 * extensions['resilience'] +
                0.05 * extensions['option_value'] + 0.10 * extensions['acquisition_appeal']))
        for field, draws_with_point in ({'sim_score': score_draws[idea]} | metrics | extensions).items():
            add_estimate(row, field, draws_with_point)
        ranking.append(row)

    frame = pd.DataFrame(ranking).sort_values(['sim_score', 'id'], ascending=[False, True], ignore_index=True)
    ties = overlapping_ids({row.id: (row.sim_score_ci_low, row.sim_score_ci_high)
                            for row in frame.itertuples()})
    frame.insert(0, 'rank', np.arange(1, len(frame) + 1))
    frame.insert(3, 'tie_status', ['동률' if ties[idea] else '' for idea in frame.id])
    frame.insert(4, 'tied_with', ['|'.join(ties[idea]) for idea in frame.id])
    return frame, score_draws


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--draws', type=int, default=2000)
    parser.add_argument('--seed', type=int, default=66)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    source = root / 'stage3/summary_v1.csv'
    runs_dir = root / 'stage3/runs'
    attack_paths = sorted((root / 'runs/redteam').glob('summary_b*.csv'))
    acquirer_path = root / 'runs/acquirers.csv'
    summary = pd.read_csv(source, dtype={'id': str})
    redteam = pd.concat([pd.read_csv(path, dtype={'id': str}) for path in attack_paths]) if attack_paths else None
    acquirers = pd.read_csv(acquirer_path, dtype={'id': str}) if acquirer_path.is_file() else None
    frame, _ = bootstrap_ranking(summary, runs_dir, redteam=redteam, acquirers=acquirers,
                                 draws=args.draws, seed=args.seed)
    sources = {
        'metric_source_url': runs_dir.as_uri(),
        'summary_source_url': source.as_uri(),
        'score_source_url': (root / 'plan/execution_plan.md').as_uri(),
        'bootstrap_method_url': Path(__file__).resolve().as_uri(),
        'resilience_source_urls': ' '.join(path.as_uri() for path in attack_paths),
        'option_value_source_url': (root / 'runs/tournament').as_uri(),
        'acquisition_appeal_source_url': acquirer_path.as_uri() if acquirers is not None else '',
    }
    output = root / 'stage4/final_ranking_v0.csv'
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.assign(**sources).to_csv(output, index=False, encoding='utf-8-sig')
    print(f'{len(frame)}개 아이디어 저장. 동률 {frame.tie_status.eq("동률").sum()}개. {output}')


if __name__ == '__main__':
    main()
