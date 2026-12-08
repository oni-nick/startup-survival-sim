"""공통 충격 일정, 수요를 아는 월별 정책과 실패 부검."""

import json
import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from sim.schema import Action


ShockKind = Literal['recession', 'platform_entry', 'channel_cost', 'channel_block']
SHOCK_EVENTS = {
    'recession': 'downturn',
    'platform_entry': 'platform_free',
    'channel_cost': 'channel_cost_shock',
    'channel_block': 'channel_block',
}


@dataclass(frozen=True)
class Shock:
    """월은 1부터 센다. 기간 생략 시 실행 종료까지 지속한다."""

    kind: ShockKind
    month: int
    duration: int | None = None

    def __post_init__(self):
        if self.kind not in SHOCK_EVENTS or self.month < 1 or (
                self.duration is not None and self.duration < 1):
            raise ValueError('충격 종류, 시작 월 또는 지속 기간이 잘못되었습니다')

    def active(self, month):
        return self.month <= month and (self.duration is None or month < self.month + self.duration)


def shock_effects(shocks, month, main, channel_count, env, events):
    active = {shock.kind for shock in shocks if shock.active(month)}
    for shock in shocks:
        if month == shock.month:
            events.append({'type': SHOCK_EVENTS[shock.kind], 'shock': shock.kind,
                           'duration': shock.duration})
    recession = 'recession' in active
    conversion = 0.7 if recession else 1
    costs = np.full(channel_count, 1.4 if recession else 1.)
    if 'platform_entry' in active:
        conversion *= env['platform_conversion_multiplier']
    blocked = None
    if main is not None:
        if 'channel_cost' in active:
            costs[main] *= 2
        if 'channel_block' in active:
            blocked = main
    return conversion, costs, blocked, recession


def oracle_action(card, action, budgets, prices, weights, unit_costs, conversion, season, prospects,
                  b2b, cap, trial, purchase, wtp, margin, collection_horizon, current_value, setup_horizon):
    """현재 월에 가능한 가격·채널 조합 중 기대 현금 기여가 가장 큰 조합을 고른다."""
    best = Action(apply_grant=action.apply_grant, allocation=action.allocation, ad_budget_krw=0)
    best_value = float(current_value.sum() * prices[0])
    total = float(budgets.sum())
    for price in dict.fromkeys(prices):
        baseline = float(current_value.sum() * price)
        if baseline > best_value:
            best_value = baseline
            best = best.model_copy(update={'price_krw_month': price, 'channel_budgets_krw': None})
        response = np.divide(wtp, wtp + price, out=np.ones_like(wtp, dtype=float), where=wtp + price > 0)
        for index, channel in enumerate(card.channels):
            if not weights[index].any():
                continue
            reach_per_won = weights[index] / weights[index].sum() * season / unit_costs[index]
            saturation = np.divide(prospects, reach_per_won, out=np.zeros_like(prospects, dtype=float),
                                   where=reach_per_won > 0).max()
            for spend in dict.fromkeys((min(total / 2, saturation), min(total, saturation))):
                leads = np.minimum(prospects, spend * reach_per_won) * conversion * trial
                meetings = leads[b2b].sum()
                if meetings > cap:
                    leads[b2b] *= cap / meetings
                value = (price * collection_horizon + card.pricing.setup_fee_krw * setup_horizon)
                expected = float((leads * purchase * response) @ value) * margin - spend + baseline
                if expected > best_value and spend > 0:
                    best_value = expected
                    best = best.model_copy(update={'price_krw_month': price,
                                                   'channel_budgets_krw': {channel.name: spend}})
    return best


EVENT_CAUSES = {
    'price_cut': 'competitor_price_cut',
    'platform_free': 'platform_entry',
    'channel_cost_shock': 'channel_cost',
    'channel_block': 'channel_cost',
    'team_burnout': 'team_burnout',
    'team_departure': 'team_burnout',
    'regulation': 'regulation',
}


def classify_failure(rows):
    """규칙의 우선순위로 1차 원인과 동반 신호를 분류한다."""
    if not rows or not rows[-1].get('failed'):
        return None
    end = rows[-1]
    recent = rows[-3:]
    causes = set()
    for row in rows:
        events = row.get('events', [])
        if isinstance(events, str):
            events = json.loads(events)
        for event in events:
            kind = event['type']
            cause = EVENT_CAUSES.get(kind)
            duration = event.get('duration')
            if cause is not None and (duration is None or row['month'] + duration > recent[0]['month']):
                causes.add(cause)
            if (kind == 'grant_application' and event.get('selected') is False
                    and event.get('possible_cash_month', row['month']) <= end['month']):
                causes.add('grant_rejected')
    gap = -end['cash']
    if end.get('accounts_receivable', 0) > 0:
        causes.add('collection_delay')
    lost = sum(row.get('churn', 0) for row in recent)
    if lost > sum(row.get('purchases', 0) for row in recent):
        causes.add('churn')
    if not causes.intersection({'churn', 'collection_delay'}):
        causes.add('weak_demand')
    priority = ('regulation', 'team_burnout', 'churn', 'competitor_price_cut', 'platform_entry',
                'channel_cost', 'grant_rejected', 'collection_delay', 'weak_demand')
    ranked = [cause for cause in priority if cause in causes]
    if end.get('accounts_receivable', 0) >= gap > 0:
        ranked.remove('collection_delay')
        ranked.insert(0, 'collection_delay')
    # 추정. 높은 지원 과부하가 이어져도 실제 이탈 사건과 동일하게 취급하지 않는다.
    if 'team_burnout' not in causes and len(recent) == 3 and all(
            row.get('support_overload', 0) >= 0.5 for row in recent):
        ranked.append('team_burnout')
    return {'primary': ranked[0], 'contributors': ranked[1:]}
