"""급여 0원 + 충격 0 변형 4단계 팀 시뮬레이션. 원본 stage4/는 건드리지 않는다.

실행: python -m sim.team_run_nosalary_noshock [--keep-burn-floor]

바꾼 것
- 창업자 급여: unpaid_months=18 이라 wage, 4대보험, 퇴직적립이 매달 0.
- 확정 충격(W48 경기침체·플랫폼 진입·채널비용): shocks=() 로 전달하지 않음.
- 무작위 거시 위험(경기침체, 채널비용 충격, 연 플랫폼 무료화): monthly_hazard를 0으로 고정.
유지
- 경쟁사 가격 인하·기능 복제 대응(competitor_response_probability), 신규 진입, 규제, 수금 지연, 이탈.
- 시드, REPS, 후보 30개, 보정 카드, 가중치, 자금 시나리오.
월 소진액
- 기본: zero_revenue_runway=None. 월 고정비는 카드/환경 설정의 비급여 항목만 쓴다.
- --keep-burn-floor: 원래의 자본금/3개월 소진 하한(약 157만/월)을 유지. 민감도 확인용.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

import sim.engine as engine
from sim import team_run
from sim.policy_check import MONTHS

OUT = Path('stage4_nosalary_noshock')


def make_engine(keep_floor, audit):
    def run_engine(card, scenario, seed, **kwargs):
        kwargs['shocks'] = ()
        kwargs['unpaid_months'] = MONTHS
        if not keep_floor:
            kwargs['zero_revenue_runway'] = None
        log = engine.simulate(card, scenario, seed, **kwargs)
        audit['runs'] += 1
        audit['months'] += len(log)
        for row in log:
            for column in ('wage', 'social_insurance', 'retirement_reserve'):
                audit[column] += row[column]
            audit['fixed_cost_total'] += row['fixed_cost']
            for event in json.loads(row['events']):
                audit['events'][event['type']] += 1
        return log
    return run_engine


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--keep-burn-floor', action='store_true')
    args = parser.parse_args()
    output = OUT / 'sensitivity_burn_floor' if args.keep_burn_floor else OUT
    output.mkdir(parents=True, exist_ok=True)
    audit = Counter(runs=0, months=0, wage=0.0, social_insurance=0.0, retirement_reserve=0.0, fixed_cost_total=0.0)
    audit['events'] = Counter()
    engine.monthly_hazard = lambda annual: 0.0
    team_run.run(output, make_engine(args.keep_burn_floor, audit))
    audit['events'] = dict(audit['events'])
    (output / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding='utf8')
    print(json.dumps(audit, ensure_ascii=False))


if __name__ == '__main__':
    main()

