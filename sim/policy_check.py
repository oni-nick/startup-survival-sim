"""W48의 정책 생존율과 피벗 선택권 가치를 같은 시드에서 빠르게 비교한다."""

import argparse
import json
from collections import Counter
from pathlib import Path

from sim.engine import Scenario, Shock, simulate
from sim.run import SCENARIOS, idea_index
from sim.schema import load_inputs


POLICIES = ('rule', 'playbook', 'oracle')
SHOCKS = (Shock('recession', 4, 3), Shock('platform_entry', 7), Shock('channel_cost', 10, 3))
MONTHS = 18
# 추정. 급여·고정비를 반영한 현금 경계 확인용 보조 시나리오.
BOUNDARY_SCENARIOS = (Scenario(205_000_000, 'A'), Scenario(265_000_000, 'B'))


def compare(reps, scenarios):
    totals = {scenario.key: Counter() for scenario in scenarios}
    results, reversals = [], []
    for path in sorted(Path('sim/ideas').glob('*.yaml')):
        card, personas, book = load_inputs(path)
        for scenario in scenarios:
            counts = Counter()
            discrepancies = []
            for rep in range(reps):
                seed = 1000 * idea_index(card.id) + rep
                settings = dict(common_seed=rep, personas=personas, playbook=book,
                                shocks=SHOCKS, months=MONTHS)
                logs = {policy: simulate(card, scenario, seed, policy=policy, **settings)
                        for policy in POLICIES}
                logs['no_pivot'] = simulate(card, scenario, seed, policy='playbook',
                                            pivot_allowed=False, **settings)
                survival = {policy: log[-1]['month'] == MONTHS and log[-1]['cash'] > 0
                            for policy, log in logs.items()}
                counts.update({policy: int(alive) for policy, alive in survival.items()})
                counts['pivots'] += sum(event['type'] == 'pivot' for row in logs['playbook']
                                        for event in json.loads(row['events']))
                for higher, lower in (('oracle', 'playbook'), ('playbook', 'rule')):
                    if not survival[higher] and survival[lower]:
                        end = logs[higher][-1]
                        same_month = logs[lower][end['month'] - 1]
                        ledgers = {}
                        for column in ('collections', 'grant_income', 'wage', 'ad_spend'):
                            ledgers[column] = round(sum(row[column] for row in logs[higher])
                                                    - sum(row[column] for row in logs[lower][:end['month']]))
                        discrepancies.append(dict(rep=rep, higher=higher, lower=lower, month=end['month'],
                                                  cause=end['failure_cause'], cash=round(end['cash']),
                                                  other_cash=round(same_month['cash']), **ledgers))
            totals[scenario.key].update(counts)
            results.append({'id': str(card.id), 'scenario': scenario.key, **counts})
            for higher, lower in (('oracle', 'playbook'), ('playbook', 'rule')):
                if counts[higher] < counts[lower]:
                    reversals.append(dict(id=str(card.id), scenario=scenario.key,
                                          higher=higher, lower=lower, rates=dict(counts),
                                          paths=[row for row in discrepancies if row['higher'] == higher]))
    return {'reps': reps, 'totals': totals, 'results': results, 'reversals': reversals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reps', type=int, default=4)
    parser.add_argument('--near-boundary', action='store_true', help='현금 경계에 가까운 보조 시나리오')
    args = parser.parse_args()
    if args.reps < 1:
        parser.error('반복 수는 1회 이상이어야 합니다')
    scenarios = BOUNDARY_SCENARIOS if args.near_boundary else SCENARIOS
    print(json.dumps(compare(args.reps, scenarios), ensure_ascii=False))


if __name__ == '__main__':
    main()
