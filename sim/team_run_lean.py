"""lean 비용 변형: 급여 0 · 충격 0 · 소진 하한 없음 + SaaS 5만/월 + 광고비 절반. stage4_lean/에 쓴다.

실행: python -m sim.team_run_lean
- SaaS: env saas_tools_monthly를 5만 원 고정으로 덮어씀(원래 값 40만, 범위 20만~100만 삼각분포). 기장·주소지는 그대로.
- 광고비: channel_plan이 돌려주는 채널 예산(월 광고 예산)에 0.5를 곱함. CAC(고객당 획득 비용)는 바꾸지 않음.
  계획 예산이 광고 현금 상한보다 클 때만 상한이 걸리므로 실제 지출은 대략 절반이 될 수 있음.
- 나머지(급여 0, 충격 0, 시드, REPS, 후보)는 stage4_nosalary_noshock와 동일.
"""

import json
from collections import Counter
from pathlib import Path

import sim.engine as engine
from sim import team_run
from sim.policy_check import MONTHS

OUT = Path('stage4_lean')
AD_MULTIPLIER = 0.5
SAAS_KRW = 50_000
original_channel_plan = engine.channel_plan


def lean_channel_plan(*args, **kwargs):
    return original_channel_plan(*args, **kwargs) * AD_MULTIPLIER


def make_engine(audit):
    def run_engine(card, scenario, seed, **kwargs):
        kwargs['shocks'] = ()
        kwargs['unpaid_months'] = MONTHS
        kwargs['zero_revenue_runway'] = None
        kwargs['env'] = {'saas_tools_monthly': {'value': SAAS_KRW}}
        log = engine.simulate(card, scenario, seed, **kwargs)
        audit['runs'] += 1
        audit['months'] += len(log)
        for row in log:
            for column in ('wage', 'social_insurance', 'retirement_reserve', 'fixed_cost', 'ad_spend', 'collections'):
                audit[column] += row[column]
            for event in json.loads(row['events']):
                audit['events'][event['type']] += 1
        return log
    return run_engine


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    audit = Counter(runs=0, months=0)
    audit['events'] = Counter()
    engine.monthly_hazard = lambda annual: 0.0
    engine.channel_plan = lean_channel_plan
    team_run.run(OUT, make_engine(audit))
    audit['events'] = dict(audit['events'])
    (OUT / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding='utf8')
    print(json.dumps(audit, ensure_ascii=False))


if __name__ == '__main__':
    main()
