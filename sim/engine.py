"""월별 한국 시장 시뮬레이션. simulate는 재현 가능한 월별 상태 목록을 반환한다."""

import json
import math
import operator
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from sim.extensions import Shock, classify_failure, oracle_action, shock_effects
from sim.schema import Action, Allocation, Persona, read_yaml


@dataclass(frozen=True)
class Scenario:
    capital: int
    salary: str

    def __post_init__(self):
        if self.capital < 0 or self.salary not in {'A', 'B', 'C'}:
            raise ValueError('초기 자본은 음수가 아니어야 하며 급여 시나리오는 A, B, C 중 하나입니다')

    @property
    def key(self):
        return f'{self.capital}_{self.salary}'


@lru_cache(maxsize=1)
def load_environment():
    path = Path(__file__).parent / 'params' / 'korea_env.yaml'
    return {row['id']: row for row in read_yaml(path)['params']}


def draw(rng, value):
    if isinstance(value, (tuple, list)):
        lo, mid, hi = value
        value = mid if lo == hi else rng.triangular(lo, mid, hi)
    return value


def whole_months(value, uniform):
    lower = math.floor(value)
    return lower + int(uniform < value - lower)


def sample_environment(environment, rng):
    values = {}
    for key, record in (load_environment() | (environment or {})).items():
        if isinstance(record, dict):
            value = record['value']
            lo, hi = record.get('low'), record.get('high')
            if lo is not None or hi is not None:
                value = (value if lo is None else lo, value, value if hi is None else hi)
        else:
            value = record
        values[key] = draw(rng, value)
    return values


def monthly_hazard(annual):
    return 1 - (1 - annual) ** (1 / 12)


OPS = dict(lt=operator.lt, lte=operator.le, eq=operator.eq, ne=operator.ne,
           gte=operator.ge, gt=operator.gt)


def matches(condition, dashboard):
    if condition == 'always':
        return True
    for key, comparison in condition.items():
        checks = comparison if isinstance(comparison, dict) else {'eq': comparison}
        if not all(OPS[op](dashboard[key], value) for op, value in checks.items()):
            return False
    return True


def decide(card, playbook, dashboard, env, pivot_available=True):
    if playbook:
        for index, rule in enumerate(playbook.rules, 1):
            if (pivot_available or not rule.action.pivot) and matches(rule.condition, dashboard):
                return rule.action, index
    return Action(apply_grant=(card.grant_eligible and
                              dashboard['month'] == env['rule_grant_application_month'])), None


def get_allocation(launched, env):
    if launched:
        sales = env['post_mvp_sales_share']
        support = (1 - sales) * env['post_mvp_support_share_of_nonsales']
        other = (1 - sales - support) / 2
        return Allocation(development=other, sales=sales, marketing=other, support=support)
    development = env['pre_mvp_development_share']
    return Allocation(development=development, sales=(1 - development) / 2,
                      marketing=(1 - development) / 2)


def prepare_audience(card, personas, env, rng):
    grouped = defaultdict(list)
    for persona in personas:
        grouped[persona.segment].append(persona)
    audience = []
    for segment in card.segments:
        group = grouped[segment.name] or [Persona(id='default', segment=segment.name)]
        weights = np.array([person.weight for person in group])
        target = math.floor(segment.population * segment.reachable_share)
        shares = target * weights / weights.sum()
        sizes = np.floor(shares).astype(np.int64)
        order = np.argsort(-(shares - sizes), kind='stable')
        sizes[order[:target - sizes.sum()]] += 1
        for person, size in zip(group, sizes):
            wtp = draw(rng, person.wtp_krw_month if person.wtp_krw_month is not None else segment.wtp_krw_month)
            if person.budget_krw_month is not None:
                wtp = min(wtp, person.budget_krw_month)
            method = person.payment_method or card.pricing.payment_method or ('invoice' if segment.kind == 'b2b' else 'card')
            fee_rate = env[dict(card='pg_card_fee', invoice='direct_bank_transfer_fee',
                                bank_transfer='direct_bank_transfer_fee', app_store='appstore_fee_small_business',
                                google_play='gplay_fee_with_gpb')[method]]
            collection_lag = person.collection_lag_months
            if collection_lag is None:
                collection_lag = env['b2b_collection_lag_months'] if method == 'invoice' else 0
            trial = person.trial_probability
            if trial is None:
                trial = env['default_trial_probability']
            literacy = 1
            if person.digital_literacy in {'low', '낮음'}:
                literacy = env['low_literacy_trial_multiplier']
            elif person.digital_literacy in {'high', '높음'}:
                literacy = env['high_literacy_trial_multiplier']
            support = segment.support_hours_per_customer
            sale_lag = draw(rng, person.sales_cycle_months or card.sales_cycle_months)
            collection_lag = draw(rng, collection_lag)
            sale_roll, collection_roll = rng.random(2)
            audience.append(dict(
                size=size,
                id=f'{segment.name}/{person.id}', b2b=segment.kind == 'b2b', wtp=wtp,
                segment=segment.name,
                trial=min(1, trial * literacy), purchase=person.purchase_probability,
                churn=person.churn_multiplier / literacy, reasons=person.churn_reasons,
                support=env['support_hours_per_customer'] if support is None else support,
                sale_lag=whole_months(sale_lag, sale_roll),
                collection_lag=whole_months(collection_lag, collection_roll), fee_rate=fee_rate,
                preferred=person.preferred_channels,
            ))
    return audience


def integer_draw(values, uniforms):
    """공통 분위수를 쓰는 확률적 반올림."""
    return np.floor(values + uniforms).astype(np.int64)


def channel_plan(card, action, cash, capital, allocation, env, focus_channel=None):
    raw = action.ad_budget_krw
    if raw is None:
        raw = card.monthly_ad_budget_krw
    if raw is None:
        base_marketing = (1 - env['pre_mvp_development_share']) / 2
        raw = capital * env['monthly_ad_capital_share'] * min(1, allocation.marketing / base_marketing) if base_marketing else 0
    shares = np.array([channel.budget_share for channel in card.channels], dtype=float)
    budgets = raw * shares / shares.sum() if shares.sum() else shares
    if action.channel_budgets_krw is not None:
        budgets = np.array([action.channel_budgets_krw.get(channel.name, 0) for channel in card.channels])
    if focus_channel is not None:
        total = budgets.sum()
        budgets.fill(0)
        budgets[focus_channel] = total
    return budgets * min(1, max(0, cash) * env['monthly_ad_cash_cap'] / budgets.sum()) if budgets.sum() else budgets


def competition(card, env, rng, month, share, market, active, scheduled, platform_live, events):
    for label, kind, strength, cut in scheduled.pop(month, []):
        active[label] = kind, strength, cut
        events.append({'type': kind, 'competitor': label})
    for rival in card.competitors:
        trigger = env['competitor_share_trigger'] if rival.share_trigger is None else rival.share_trigger
        probability = env['competitor_response_probability'] if rival.response_probability is None else rival.response_probability
        roll, kind_roll, cut_roll, delay_roll, free_roll, rounding_roll = rng.random(6)
        if share > trigger and rival.name not in active and roll < probability:
            kind = rival.response_type
            if kind == 'either':
                kind = 'price_cut' if kind_roll < 0.5 else 'feature_copy'
            cut = quantile(rival.price_cut or env['competitor_price_cut'], cut_roll)
            if kind == 'price_cut':
                active[rival.name] = kind, rival.strength, cut
                events.append({'type': kind, 'competitor': rival.name, 'price_krw': rival.price_krw * (1 - cut)})
            else:
                delay = max(1, whole_months(quantile(rival.delay_months or env['competitor_copy_delay'], delay_roll),
                                            rounding_roll))
                active[rival.name] = 'scheduled', 0, 0
                scheduled[month + delay].append((rival.name, kind, rival.strength, 0))
                events.append({'type': 'feature_copy_announced', 'competitor': rival.name, 'due_month': month + delay})
        free = rival.annual_free_probability
        free = env['annual_platform_free_probability'] if free is None else free
        if rival.platform and rival.name not in platform_live and free_roll < monthly_hazard(free):
            platform_live.add(rival.name)
            events.append({'type': 'platform_free', 'competitor': rival.name})
    free = card.annual_platform_free_probability
    if free is None:
        free = 0 if any(rival.platform for rival in card.competitors) else env['annual_platform_free_probability']
    if rng.random() < monthly_hazard(free) and 'market' not in platform_live:
        platform_live.add('market')
        events.append({'type': 'platform_free'})
    entry_rate = env['annual_new_entrants'] * market / (market + env['reference_market_size']) * 2
    entrants = rng.poisson(entry_rate / 12)
    if entrants:
        events.append({'type': 'new_entrant', 'count': int(entrants)})
    return entrants


def quantile(value, uniform):
    if not isinstance(value, (tuple, list)):
        return value
    lo, mid, hi = value
    split = (mid - lo) / (hi - lo) if hi != lo else 0
    if uniform < split:
        return lo + math.sqrt(uniform * (hi - lo) * (mid - lo))
    return hi - math.sqrt((1 - uniform) * (hi - lo) * (hi - mid))


def simulate(card, scenario, seed, *, common_seed=None, months=18, personas=(), playbook=None,
             grants_enabled=True, env=None, investments=None, policy=None, shocks=(), pivot_allowed=None,
             team_hours=None, unpaid_months=0, zero_revenue_runway=None, tips_recommended=False):
    """정책을 명시하면 확장 규칙을 적용한다. 기존 호출은 1라운드 규칙을 따른다."""
    if months < 1:
        raise ValueError('시뮬레이션 기간은 한 달 이상이어야 합니다')
    investments = investments or {}
    shocks = tuple(shocks)
    extended = policy is not None or bool(shocks) or pivot_allowed is not None
    if policy is None:
        policy = 'playbook' if playbook else 'rule'
    if policy not in {'rule', 'playbook', 'oracle'} or (policy == 'playbook' and playbook is None):
        raise ValueError('정책은 rule, playbook, oracle 중 하나이며 playbook 정책에는 규칙이 필요합니다')
    pivot_allowed = pivot_allowed is not False
    if any(month < 1 or amount < 0 or not math.isfinite(amount) for month, amount in investments.items()):
        raise ValueError('투자 유입은 1개월 이후의 음수가 아닌 금액이어야 합니다')
    common_seed = seed if common_seed is None else common_seed
    env = sample_environment(env, np.random.default_rng([common_seed, 0]))
    demand_share = env.get('monthly_hidden_demand_share', 0.02)  # 추정. 계획 B-3의 월별 만료율.
    if not 0 <= demand_share <= 1:
        raise ValueError('월별 숨은 수요 비율은 0~1이어야 합니다')
    rng = np.random.default_rng([seed, 1])
    audience = prepare_audience(card, personas, env, rng)
    size = np.array([person['size'] for person in audience])
    b2b = np.array([person['b2b'] for person in audience])
    vector = lambda key: np.array([person[key] for person in audience])
    wtp, trial, fee_rate = vector('wtp'), vector('trial'), vector('fee_rate')
    sale_lag, collection_lag = vector('sale_lag'), vector('collection_lag')
    purchase = np.array([p['purchase'] if p['purchase'] is not None else env['meeting_to_purchase_rate'] for p in audience])
    support, churn_multiplier = vector('support'), vector('churn')
    preferred = [np.array([not p['preferred'] or ch.name in p['preferred'] for p in audience]) for ch in card.channels]
    groups = len(audience)
    market = sum(segment.population for segment in card.segments)
    earned = np.zeros(groups, dtype=np.int64)
    customers = earned.copy()
    waitlist = earned.copy()
    expired = earned.copy()
    expansion_balance = np.zeros(groups)
    pending = defaultdict(lambda: np.zeros(groups, dtype=np.int64))
    receivable, grants, scheduled = defaultdict(float), defaultdict(float), defaultdict(list)
    rivals, platforms = {}, set()
    cash, price, team_size = float(scenario.capital), card.pricing.price_krw_month, int(env['team_size'])
    monthly_salary = {'A': env['min_wage_monthly_2027'], 'B': env['salary_b_krw'], 'C': env['salary_c_krw']}[scenario.salary]
    fixed_cost = card.monthly_fixed_cost_krw
    if fixed_cost is None:
        fixed_cost = sum(env[k] for k in ('bookkeeping_monthly', 'virtual_office_monthly', 'saas_tools_monthly', 'office_monthly_krw'))
    base_hours = team_size * env['person_hours_month'] * env['pre_mvp_development_share']
    initial_team_size = team_size
    initial_hours = team_hours if team_hours is not None else team_size * env['person_hours_month']
    if zero_revenue_runway:
        # 무매출 런웨이가 나타내는 월 소진액에서 기본 광고비를 빼 중복 계상을 피한다.
        baseline_ads = card.monthly_ad_budget_krw
        if baseline_ads is None:
            baseline_ads = scenario.capital * env['monthly_ad_capital_share']
        fixed_cost = max(fixed_cost, scenario.capital / zero_revenue_runway - baseline_ads)
    required_hours = draw(rng, card.mvp_months) * base_hours
    margin, churn, expand = (draw(rng, value) for value in (card.gross_margin, card.monthly_churn, card.monthly_expansion))
    calibration = env['conversion_calibration'] if card.conversion_calibration is None else card.conversion_calibration
    cac = [draw(rng, channel.cac_krw) for channel in card.channels]
    main_channel = max(range(len(cac)), key=lambda i: card.channels[i].budget_share, default=None)
    channel_names = [channel.name for channel in card.channels]
    segments = vector('segment')
    segment_names = [segment.name for segment in card.segments]
    target_segment = focus_channel = None
    pivot_hours = 0.0
    macro = np.random.default_rng([common_seed, 2]).random((months, 2))
    log, regulation_effects = [], []
    development = vat_balance = 0.0
    launched = applied = pivoted = False
    downturn_until = channel_shock_until = entrants = 0
    dashboard = dict(cash=cash, customers=0, mrr=0, pipeline=0, churn=0, churn_reason='',
                     runway=math.inf, launched=False, team_size=team_size, capacity_pressure=False,
                     reach=0, interest=0, trials=0, meetings=0, purchases=0)
    for month, (economy_roll, cost_roll) in enumerate(macro, 1):
        events = []
        event_rng = np.random.default_rng([seed, 3, month])
        funnel_rng = np.random.default_rng([seed, 4, month])
        if month > downturn_until and economy_roll < monthly_hazard(env['annual_downturn_probability']):
            downturn_until = month + env['market_shock_months'] - 1
            events.append({'type': 'downturn'})
        if month > channel_shock_until and cost_roll < monthly_hazard(env['annual_channel_shock_probability']):
            channel_shock_until = month + env['market_shock_months'] - 1
            events.append({'type': 'channel_cost_shock'})
            if extended:
                events[-1]['duration'] = env['market_shock_months']
        regulation_cost = 0
        for rule in card.regulation.events:
            if event_rng.random() < rule.probability and (rule.month is None or rule.month == month):
                regulation_effects.append((month + rule.duration_months - 1, rule))
                regulation_cost += rule.cost_krw
                events.append({'type': 'regulation', 'name': rule.name})
                if extended:
                    events[-1]['duration'] = rule.duration_months
        regulation_effects = [(end, rule) for end, rule in regulation_effects if end >= month]
        blocked = card.regulation.gate in {'blocked', 'prohibited', '불가'} or any(rule.block_sales for _, rule in regulation_effects)
        market_customers = customers.sum() if card.pricing.recurring else earned.sum()
        entrants += competition(card, env, event_rng, month, market_customers / max(1, market), market,
                                rivals, scheduled, platforms, events)
        competition_factor = env['platform_conversion_multiplier'] ** len(platforms)
        competition_factor *= (1 - env['entrant_conversion_penalty']) ** entrants
        competition_factor *= math.prod(1 - strength * (cut if kind == 'price_cut' else env['feature_copy_conversion_penalty'])
                                        for kind, strength, cut in rivals.values())
        demand = competition_factor * math.prod(rule.conversion_multiplier for _, rule in regulation_effects)
        if month <= downturn_until:
            demand *= env['downturn_conversion_multiplier']

        forced_conversion, cost_factors, closed_channel, recession = shock_effects(
            shocks, month, main_channel, len(cac), env, events)
        demand *= forced_conversion
        # 기존 자발 충격은 확장 일정과 별도로 적용한다.
        if month <= channel_shock_until:
            cost_factors *= env['channel_shock_cost_multiplier']
        can_pivot = not extended or (pivot_allowed and launched and not pivot_hours and month % 3 == 0)
        action, matched = decide(card, playbook if policy == 'playbook' else None,
                                 dashboard | {'month': month}, env, can_pivot)
        if matched is not None:
            events.append({'type': 'policy_rule', 'rule': matched})
        team_size += action.hire
        if action.hire:
            events.append({'type': 'hire', 'count': action.hire})
        if action.price_krw_month is not None:
            price = action.price_krw_month
        price *= action.price_multiplier or 1
        if not extended and action.pivot and not pivoted:
            launched, pivoted, development = False, True, 0
            pending.clear()
            waitlist.fill(0)
            events.append({'type': 'pivot'})
        pivot_started = extended and action.pivot
        pivot_lost = np.zeros(groups, dtype=np.int64)
        if pivot_started:
            pivot_rng = np.random.default_rng([seed, 6, month])
            weeks = int(pivot_rng.integers(4, 9))
            pivot_hours = weeks * base_hours / 4  # 추정. 한 달을 개발 4주로 환산한다.
            pivot_lost = integer_draw(customers * 0.15, pivot_rng.random(groups))  # 추정. 기존 고객 15%.
            if action.pivot_segment is not None:
                if action.pivot_segment not in segment_names:
                    raise ValueError('피벗 타깃이 카드에 없습니다')
                target_segment = action.pivot_segment
            if action.pivot_channel is not None:
                if action.pivot_channel not in channel_names:
                    raise ValueError('피벗 채널이 카드에 없습니다')
                focus_channel = channel_names.index(action.pivot_channel)
            if all(value is None for value in (action.pivot_segment, action.pivot_channel,
                                               action.price_krw_month, action.price_multiplier)):
                if len(segment_names) > 1:
                    target_segment = segment_names[(segment_names.index(target_segment) + 1) % len(segment_names)
                                                   if target_segment is not None else 1]
                elif len(cac) > 1:
                    focus_channel = ((main_channel if focus_channel is None else focus_channel) + 1) % len(cac)
                else:
                    price *= 0.85  # 추정. 대체 타깃과 채널이 없을 때의 가격 변경.
            events.append({'type': 'pivot', 'development_weeks': weeks,
                           'customers_lost': int(pivot_lost.sum()), 'target': target_segment,
                           'channel': None if focus_channel is None else channel_names[focus_channel],
                           'price_krw_month': price})
        if action.apply_grant and card.grant_eligible and grants_enabled and not applied:
            applied = True
            win_roll, lag_roll = np.random.default_rng([common_seed, 5, month]).random(2)
            won = win_roll < env['grant_win_rate_estimate']
            lag = env['tips_lead_time_months'] if tips_recommended else env['grant_first_cash_lag_months']
            due = month + max(1, whole_months(lag, lag_roll))
            if won:
                grants[due] += env['tips_rnd_max'] / 24 if tips_recommended else env['chp_avg_grant_2026']
            events.append({'type': 'grant_application', 'selected': bool(won)})
            if extended:
                events[-1]['possible_cash_month'] = due
        allocation = action.allocation or get_allocation(launched, env)
        hours = initial_hours + (team_size - initial_team_size) * env['person_hours_month']
        available_fte = hours / env['person_hours_month'] if team_hours is not None else team_size
        if pivot_hours and action.allocation is None:
            allocation = get_allocation(False, env)
        development_work = allocation.development * hours
        pivot_hours = max(0, pivot_hours - development_work)
        development += development_work
        if not launched and not blocked and development >= required_hours and month > card.regulation.launch_delay_months:
            launched = True
            events.append({'type': 'launch'})

        budgets = channel_plan(card, action, cash, scenario.capital, allocation, env, focus_channel)
        reached = interested = meetings = 0
        available = size - earned - expired
        reserved = sum(pending.values(), np.zeros(groups, dtype=np.int64))
        prospects = np.maximum(0, available - reserved)
        support_needed = customers @ support
        support_overload = max(0, 1 - allocation.support * hours / support_needed) if support_needed else 0
        churned = pivot_lost + np.minimum(customers - pivot_lost, integer_draw((customers - pivot_lost) * np.clip(
            churn * churn_multiplier + env['support_churn_penalty'] * support_overload, 0, 1), funnel_rng.random(groups)))
        expansion_balance *= np.divide(customers - churned, customers, out=np.zeros(groups), where=customers > 0)
        customers -= churned
        expansion_balance += (customers * price + expansion_balance) * expand
        season = env['season_holiday_b2b_mult'] if (month - 1) % 12 + 1 in (2, 9) else 1
        season = np.where(b2b, season, 1)
        cap = math.floor(available_fte * allocation.sales * env['sales_meetings_per_fte'])
        ref_cvr = env['landing_cvr_lead'] * env['default_trial_probability'] * env['meeting_to_purchase_rate']
        # 전환율 변화까지 반영한 획득 비용이 1.4배가 되도록 노출 단가를 환산한다.
        reach_cost_factors = cost_factors * (0.7 if recession else 1)
        unit_costs = np.maximum(np.array(cac) * ref_cvr * env['conversion_calibration'] * reach_cost_factors, 1e-9)
        channel_weights = [
            prospects * np.where(preference, 1, env['nonpreferred_channel_weight'])
            * (True if target_segment is None else segments == target_segment)
            if index != closed_channel and month > card.channels[index].lag_months else np.zeros(groups)
            for index, preference in enumerate(preferred)
        ]
        selling = launched and not blocked and not pivot_hours and not pivot_started
        if policy == 'oracle':
            if selling:
                horizon = months - month + 1
                customer_months = np.maximum(0, horizon - sale_lag - collection_lag)
                survival = 1 - np.clip(churn * churn_multiplier, 0, 1)
                collection_horizon = np.ones(groups)
                if card.pricing.recurring:
                    collection_horizon = sum(np.where(customer_months > n, survival ** n, 0)
                                             for n in range(horizon))
                setup_horizon = customer_months > 0
                action = oracle_action(
                    card, action, budgets, (price, card.pricing.price_krw_month * .75,
                                            card.pricing.price_krw_month, card.pricing.price_krw_month * 1.25),
                    channel_weights, unit_costs, env['landing_cvr_lead'] * min(1, demand), season,
                    prospects, b2b, cap, trial, purchase * calibration * max(1, demand), wtp, margin,
                    collection_horizon * setup_horizon, customers * (collection_lag < horizon) * margin,
                    setup_horizon)
                if action.price_krw_month is not None:
                    price = action.price_krw_month
                budgets = channel_plan(card, action, cash, scenario.capital, allocation, env)
            else:
                budgets.fill(0)
        candidates = np.zeros(groups)
        used_reach = np.zeros(groups)
        for index, budget in enumerate(budgets):
            channel = card.channels[index]
            if month <= channel.lag_months or index == closed_channel or not budget:
                budgets[index] = 0
                continue
            weights = channel_weights[index]
            reach = budget / unit_costs[index] * weights / (weights.sum() or 1)
            reach = np.minimum(reach * season, prospects - used_reach)
            used_reach += reach
            interest = reach * env['landing_cvr_lead'] * min(1, demand)
            trials = interest * trial
            candidates += trials
            reached += round(reach.sum())
            interested += round(interest.sum())
            events.append({'type': 'channel_funnel', 'channel': channel.name, 'reach': round(reach.sum()),
                           'interest': round(interest.sum()), 'trials': round(trials.sum()), 'ad_spend': float(budget)})
            if extended:
                events[-1].update(cost_multiplier=float(cost_factors[index]),
                    reach_cost_multiplier=float(reach_cost_factors[index]),
                    conversion_multiplier=forced_conversion)
        paying = np.zeros(groups, dtype=np.int64)
        orders = paying.copy()
        unmet = np.zeros(groups)
        sales_limited = False
        backlog_roll, order_roll = funnel_rng.random((2, groups))
        observed_trials = integer_draw(candidates, 1 - backlog_roll)
        trials_observed = int(observed_trials.sum()) if extended else round(candidates.sum())
        if selling:
            candidates = np.minimum(prospects, candidates + waitlist)
            waitlist.fill(0)
            meeting_demand = candidates[b2b].sum()
            sales_limited = bool(meeting_demand > cap)
            if sales_limited:
                unserved = np.where(b2b, candidates * (1 - cap / meeting_demand), 0)
                if extended:
                    unmet = unserved
                else:
                    waitlist += integer_draw(unserved, backlog_roll)
                candidates[b2b] *= cap / meeting_demand
            meetings = round(candidates[b2b].sum())
            price_response = np.divide(wtp, wtp + price, out=np.ones(groups), where=(wtp + price) > 0)
            probability = np.clip(purchase * calibration * price_response * max(1, demand), 0, 1)
            orders = np.minimum(prospects, integer_draw(candidates * probability, order_roll))
            for lag in np.unique(sale_lag):
                pending[month + lag] += np.where(sale_lag == lag, orders, 0)
            paying = np.minimum(available, pending.pop(month, paying))
            earned += paying
            if card.pricing.recurring:
                customers += paying
        else:
            if extended:
                unmet = candidates
            else:
                waitlist = np.minimum(prospects, waitlist + integer_draw(candidates, backlog_roll))
            if month in pending:
                pending[month + 1] += pending.pop(month)
        if extended:
            unreachable = np.maximum(0, prospects - np.ceil(used_reach))
            latent = integer_draw(unreachable * demand_share * min(1, demand), backlog_roll)
            unserved_trials = np.minimum(observed_trials, integer_draw(unmet, 1 - backlog_roll))
            missed = np.minimum(prospects - orders, latent + unserved_trials)
            expired += missed
            if missed.any():
                events.append({'type': 'missed_demand', 'count': int(missed.sum())})

        mrr_by_group = customers * price + expansion_balance
        one_time_by_group = paying * (card.pricing.setup_fee_krw + (0 if card.pricing.recurring else price))
        invoices = mrr_by_group + one_time_by_group
        revenue, mrr = float(invoices.sum()), float(mrr_by_group.sum())
        for lag in np.unique(collection_lag):
            receivable[month + lag] += float(invoices[collection_lag == lag].sum())
        collections = receivable.pop(month, 0.0)
        vat_rate = env['vat_rate']
        vat_balance += revenue * vat_rate
        vat_paid = vat_balance if month % 3 == 0 else 0.0
        vat_balance -= vat_paid
        wage = 0 if month <= unpaid_months else available_fte * monthly_salary
        social = wage * env['emp_total_social_rate_2027']
        reserve = wage * env['retirement_accrual_rate']
        cogs, fees = revenue * (1 - margin), float(invoices @ fee_rate)
        ad_spend, grant = float(budgets.sum()), grants.pop(month, 0.0)
        investment = float(investments.get(month, 0))
        expenses = wage + social + reserve + fixed_cost + cogs + fees + ad_spend + regulation_cost
        net_cash_flow = collections * (1 + vat_rate) + grant + investment - vat_paid - expenses
        cash += net_cash_flow
        reasons = defaultdict(float)
        for person, count in zip(audience, churned):
            weight = sum(person['reasons'].values())
            for reason, value in person['reasons'].items():
                if count and weight:
                    reasons[reason] += count * value / weight
        failure_cause = ''
        if cash < 0 and not extended:
            failure_cause = ('regulation' if blocked or regulation_effects or regulation_cost else
                             'collection_delay' if sum(receivable.values()) >= -cash else
                             'competition' if competition_factor < env['failure_competition_threshold'] else
                             'churn' if churned.sum() > paying.sum() else 'weak_demand')
            events.append({'type': 'failure', 'cause': failure_cause})
        if grant:
            events.append({'type': 'grant_received', 'amount': grant})
        if investment:
            events.append({'type': 'investment_received', 'amount': investment})
        pipeline = int(sum(batch.sum() for batch in pending.values()) + waitlist.sum())
        row = dict(month=month, cash=cash, customers=int(customers.sum() if card.pricing.recurring else earned.sum()),
                   mrr=mrr, revenue=revenue, one_time_revenue=float(one_time_by_group.sum()),
                   collections=collections, accounts_receivable=sum(receivable.values()), vat_paid=vat_paid,
                   vat_payable=vat_balance, fixed_cost=fixed_cost, wage=wage, social_insurance=social,
                   retirement_reserve=reserve, cogs=cogs, fees=fees, ad_spend=ad_spend,
                   regulation_cost=float(regulation_cost), grant_income=grant, investment_income=investment,
                   net_cash_flow=net_cash_flow,
                   operating_profit=revenue - expenses, failed=cash < 0, failure_cause=failure_cause,
                   launched=launched, team_size=team_size, development_hours=development,
                   capacity_pressure=sales_limited, support_overload=support_overload,
                   reach=reached, interest=interested, meetings=meetings, purchases=int(paying.sum()),
                   pipeline=pipeline, churn=int(churned.sum()), churn_reason=max(reasons, key=reasons.get, default=''),
                   price_krw_month=price, events=json.dumps(events, ensure_ascii=False),
                   persona_purchases=json.dumps({p['id']: int(n) for p, n in zip(audience, paying) if n}, ensure_ascii=False))
        if extended:
            if blocked or regulation_effects or (not launched and month <= card.regulation.launch_delay_months):
                events.append({'type': 'regulation', 'active': True, 'duration': 1})
            row.update(trials=trials_observed, true_demand=trials_observed + int(latent.sum()),
                       missed_demand=int(missed.sum()),
                       pivot_development_hours_remaining=pivot_hours,
                       remaining_market=int((size - earned - expired).sum()), failure_contributors='[]')
            if row['failed']:
                autopsy = classify_failure([*log, row | {'events': events}])
                row['failure_cause'] = autopsy['primary']
                row['failure_contributors'] = json.dumps(autopsy['contributors'])
                events.append({'type': 'failure', 'cause': autopsy['primary'],
                               'contributors': autopsy['contributors']})
            row['events'] = json.dumps(events, ensure_ascii=False)
        log.append(row)
        if row['failed']:
            break
        burn = -sum(entry['net_cash_flow'] for entry in log[-3:]) / min(3, len(log))
        dashboard = {key: row[key] for key in dashboard.keys() & row.keys()} | {
            'runway': cash / burn if burn > 0 else math.inf, 'trials': trials_observed}
    return log


def pivot_option_value(card, scenario, seeds, *, months=18, **options):
    """같은 시드에서 피벗 허용·금지 간 생존률 차이를 계산한다."""
    seeds = tuple(seeds)
    if not seeds:
        raise ValueError('피벗 선택권 가치에는 하나 이상의 시드가 필요합니다')

    def survives(seed, allowed):
        end = simulate(card, scenario, seed, months=months, pivot_allowed=allowed, **options)[-1]
        return end['month'] == months and end['cash'] > 0

    return sum(int(survives(seed, True)) - int(survives(seed, False)) for seed in seeds) / len(seeds)
