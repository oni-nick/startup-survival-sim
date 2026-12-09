"""CP4 재실행: python -m sim.team_run (저장소 루트에서 실행)."""

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from analysis.bootstrap import confidence_interval, draw_indices, metric_samples, score_samples
from sim.engine import Scenario
from sim.engine import simulate
from sim.policy_check import MONTHS, SHOCKS
from sim.run import idea_index, run_metrics
from sim.schema import load_inputs

SNAP = Path('stage3/config_snapshot/w39')
OUT = Path('stage4')
REPS = 100
DRAWS = 2000
# 한국화 카드에서 추출·합성·탐지·대조 알고리즘 자체가 제품인 경우의 연구개발 적합 추정.
RD = set('235 166 49 207 178 209 20 23 24 89-k1 185 152 38'.split())


def read_csv(path):
    return pd.read_csv(path, dtype={'id': str})


def run(output=OUT, engine=simulate):
    team = yaml.safe_load((OUT / 'team_profile.yaml').read_text(encoding='utf8'))['parameters']
    hours = sum(team['weekly_hours']) * team['weeks_per_month']
    assert hours == team['monthly_team_hours']
    scenario = Scenario(team['capital_krw'] + team['extra_capital_krw'], team['salary_after'])
    shortlist = read_csv('stage1/shortlist.csv').set_index('id')
    base = read_csv('stage3/summary.csv').query("policy == 'rule'").groupby('id').sim_score.mean()
    prior = read_csv(OUT / 'final_ranking_v0.csv').set_index('id')
    buyers = read_csv('runs/acquirers.csv')
    indices = draw_indices([REPS], DRAWS, 40)[REPS]
    rows = {}
    for mode in ('primary', 'secondary', 'tips_conditional'):
        program = team[mode + '_program']
        samples = []
        for key, entry in shortlist.iterrows():
            card, people, book = load_inputs(SNAP / 'ideas_calibrated' / f'{key}.yaml', SNAP)
            metrics = []
            for rep in range(REPS):
                log = engine(card, scenario, 1000 * idea_index(key) + rep, common_seed=rep,
                               months=MONTHS, personas=people, playbook=book, policy='rule', shocks=SHOCKS,
                               team_hours=hours, unpaid_months=team['unpaid_months'],
                               zero_revenue_runway=team['zero_revenue_runway'],
                               grants_enabled=program != 'none', tips_recommended=program == 'tips')
                metrics.append(run_metrics(log, MONTHS, scenario.capital))
            data, _, _ = metric_samples(metrics, indices)
            samples.append(data)
            a, b, c = card.mvp_months
            median = (a + np.sqrt((c-a)*(b-a)/2) if b >= (a+c)/2
                      else c - np.sqrt((c-a)*(c-b)/2))
            mvp = median * 640 / hours
            matched = buyers.loc[(buyers.id == key) & (buyers.interest >= 2)]
            buyer_fit = 1 if len(matched) else 0.5 if key not in set(buyers.id) else 0
            constraint = (1 + (1 if key in RD else 0.5) + buyer_fit) / 3
            cardpath = SNAP / 'ideas_calibrated' / f'{key}.yaml'
            motivation = team['motivation_default'] / 5
            row = rows.setdefault(key, dict(id=key, name=card.name, Sim=base[key], Sim_v0=prior.loc[key,'sim_score'],
                variant=bool(entry.is_variant), online_fit=1, research_fit=1 if key in RD else 0.5,
                buyer_fit=buyer_fit, clear_domestic_acquirer=bool(len(matched)),
                domestic_acquirers='·'.join(matched.acquirer) or '미평가', F_constraint=constraint,
                F_motivation=motivation, motivation_status='미확인', motivation_warning='판단 보류',
                team_mvp_months=mvp, eligible=True, source_urls=' '.join(
                    Path(p).resolve().as_uri() for p in (cardpath, OUT / 'team_profile.yaml',
                    'stage3/summary.csv', OUT / 'final_ranking_v0.csv','runs/acquirers.csv',
                    'stage1/shortlist.csv','analysis/bootstrap.py','sim/team_run.py'))))
            data['F_capacity'] = (1 - data['capacity_pressure_rate'] + min(1, 2/mvp)) / 2
            data['Fit'] = 0.4 * data['F_capacity'] + 0.35 * constraint + 0.25 * motivation
            for field in ('survival_prob','breakeven_prob','capacity_pressure_rate','first_revenue_prob',
                          'first_revenue_p50','mrr_18_p10','mrr_18_p50','mrr_18_p90','F_capacity','Fit'):
                row[f'{mode}_{field}'] = data[field][0]
            row[f'{mode}_paid_by_month3'] = np.mean([0 < (m['first_revenue'] or 0) <= 3 for m in metrics])
        fields = ('survival_prob','breakeven_prob','first_revenue_p50','mrr_end_p50','min_cash_p10')
        scores = score_samples({f: np.stack([s[f] for s in samples]) for f in fields},
                               MONTHS, (0.20,0.25,0.15,0.30,0.10))
        for key, data, score in zip(rows, samples, scores, strict=True):
            for label, values in [('Sim_team',score), ('Final',score * (0.5 + 0.5 * data['Fit']))]:
                rows[key][f'{mode}_{label}'] = values[0]
                low, high = confidence_interval(values[1:])
                rows[key][f'{mode}_{label}_ci_low'] = low
                rows[key][f'{mode}_{label}_ci_high'] = high
    remaining = sorted(rows.values(), key=lambda r: (-r['primary_Final'], r['id']))
    ranked = []
    while remaining:
        best = remaining[0]['primary_Final']
        window = [r for r in remaining if best - r['primary_Final'] < 5]
        chosen = next((r for r in window if r['clear_domestic_acquirer']), remaining[0])
        remaining.remove(chosen)
        ranked.append(chosen)
    for i, row in enumerate(ranked, 1):
        row['rank'] = i
        for label in ('Sim_team','F_capacity','Fit','Final','Final_ci_low','Final_ci_high'):
            row[label] = row['primary_' + label]
        row['tie_with'] = '|'.join(r['id'] for r in ranked if r is not row and abs(r['primary_Final']-row['Final']) < 5)
        row['tie_flag'] = bool(row['tie_with'])
    pd.DataFrame(ranked).to_csv(Path(output) / 'final_ranking.csv', index=False, encoding='utf-8-sig')


if __name__ == '__main__':
    run()

