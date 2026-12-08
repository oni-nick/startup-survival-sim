"""주간 실행의 수치 상태와 운영 작업."""

import math
from collections import defaultdict
from datetime import date, timedelta

import numpy as np

from sim.deep.agents import HOURS_PER_DAY, ROLES, team_plan
from sim.deep.calendar import CALENDAR_SOURCE
from sim.engine import channel_plan, competition, draw, get_allocation, monthly_hazard, prepare_audience

DAYS_PER_MODEL_MONTH = 28
PACKAGE_DEADLINE = date(2027, 2, 15)  # 추정. 2026년 초기창업패키지 일정 참조.
TIPS_DEADLINE = date(2027, 3, 31)  # 추정. 2026년 1분기 접수 기준.
PACKAGE_SOURCE = 'https://www.venturesquare.net/announcement/1035127'
TIPS_SOURCE = 'https://www.mss.go.kr/site/ulsan/ex/bbs/View.do?bcIdx=1065302&cbIdx=254'
TRACKED = ('reach', 'interest', 'trials', 'meetings', 'purchases', 'churn', 'revenue', 'one_time_revenue',
           'collections', 'ad_spend', 'grant_income', 'operating_profit', 'net_cash_flow', 'vat_paid')


def rng_for(seed, stream, occurrence=0):
    return np.random.default_rng([seed, stream, occurrence])


def initial_state(card, audience, capital):
    return dict(cash=float(capital), price=card.pricing.price_krw_month,
                earned=[0 for _ in audience], expired=[0 for _ in audience],
                active=[0 for _ in audience], orders=[], receivables=[], vat={}, annual_profit={},
                payroll_due=0.0, withholding_due=0.0, development=0.0, launched=False, failed=False,
                failure_month=None, team_note='', next_action=None, backlog={}, support_backlog=0.0,
                overloaded=0, last_overload_week=None, burnout={}, hires=[], hiring=None,
                grant=None, rivals={}, scheduled={}, platforms=[], entrants=0, downturn_until=0,
                channel_shock_until=0, regulation_effects=[], pivot_hours=0.0, target=None,
                focus_channel=None, dashboard={})


def observed(state, card, weeks=()):
    totals = {key: sum(week['metrics'][key] for week in weeks) for key in TRACKED}
    active = sum(state['active'])
    churn = totals['churn']
    reasons = [w['metrics']['churn_reason'] for w in weeks if w['metrics']['churn_reason']]
    burn = -totals['net_cash_flow']
    return totals | dict(cash=state['cash'], customers=active if card.pricing.recurring else sum(state['earned']),
                         active_customers=active, mrr=active * state['price'] if card.pricing.recurring else 0,
                         pipeline=sum(batch['count'] for batch in state['orders']), churn=churn,
                         churn_reason=reasons[-1] if reasons else '',
                         runway=max(0.0, state['cash'] / burn) if burn > 0 else None,
                         launched=state['launched'], failed=state['failed'], team_size=4 + len(state['hires']),
                         capacity_pressure=any(w['metrics']['capacity_pressure'] for w in weeks),
                         delayed_cs_hours=state['support_backlog'],
                         accounts_receivable=sum(batch['amount'] for batch in state['receivables']),
                         price_krw_month=state['price'])


def market_conditions(card, state, month, env, seed):
    rng = rng_for(seed, 3, month)
    events = []
    platforms = set(state['platforms'])
    scheduled = defaultdict(list, {int(k): v for k, v in state['scheduled'].items()})
    population = sum(segment.population for segment in card.segments)
    customers = sum(state['active'] if card.pricing.recurring else state['earned'])
    state['entrants'] += int(competition(card, env, rng, month, customers / max(1, population),
                                         population, state['rivals'], scheduled, platforms, events))
    state['platforms'] = sorted(platforms)
    state['scheduled'] = {str(key): value for key, value in scheduled.items()}
    factor = env['platform_conversion_multiplier'] ** len(platforms)
    factor *= (1 - env['entrant_conversion_penalty']) ** state['entrants']
    factor *= math.prod(1 - strength * (cut if kind == 'price_cut' else env['feature_copy_conversion_penalty'])
                        for kind, strength, cut in state['rivals'].values())
    for key, hazard, label in (
        ('downturn_until', 'annual_downturn_probability', 'downturn'),
        ('channel_shock_until', 'annual_channel_shock_probability', 'channel_cost_shock'),
    ):
        if month > state[key] and rng.random() < monthly_hazard(env[hazard]):
            state[key] = month + env['market_shock_months'] - 1
            events.append({'type': label})
    if month <= state['downturn_until']:
        factor *= env['downturn_conversion_multiplier']
    regulation_cost = 0.0
    for index, rule in enumerate(card.regulation.events):
        if (rule.month is None or rule.month == month) and rng.random() < rule.probability:
            state['regulation_effects'].append((month + rule.duration_months - 1, index))
            regulation_cost += rule.cost_krw
            events.append({'type': 'regulation', 'name': rule.name})
    state['regulation_effects'] = [pair for pair in state['regulation_effects'] if pair[0] >= month]
    rules = [card.regulation.events[index] for _, index in state['regulation_effects']]
    blocked = card.regulation.gate in {'blocked', 'prohibited', '불가'} or any(r.block_sales for r in rules)
    factor *= math.prod(r.conversion_multiplier for r in rules)
    return factor, blocked, regulation_cost, events


def apply_action(state, card, action, month, env, seed, tips_recommended=False):
    events = []
    if action.price_krw_month is not None:
        state['price'] = action.price_krw_month
    state['price'] *= action.price_multiplier or 1
    rng = rng_for(seed, 7, month)
    if action.pivot and state['launched'] and month % 3 == 0 and not state['pivot_hours']:
        state['pivot_hours'] = int(rng.integers(4, 9)) * env['person_hours_month'] * 0.7
        state['target'] = action.pivot_segment or state['target']
        state['focus_channel'] = action.pivot_channel or state['focus_channel']
        if not any((action.pivot_segment, action.pivot_channel, action.price_krw_month is not None,
                    action.price_multiplier)):
            if len(card.segments) > 1:
                names = [segment.name for segment in card.segments]
                previous = state['target'] or names[0]
                state['target'] = names[(names.index(previous) + 1) % len(names)]
            elif len(card.channels) > 1:
                names = [channel.name for channel in card.channels]
                previous = state['focus_channel'] or max(card.channels, key=lambda c: c.budget_share).name
                state['focus_channel'] = names[(names.index(previous) + 1) % len(names)]
            else:
                state['price'] *= 0.85
        state['active'] = [int(rng.binomial(n, 0.85)) for n in state['active']]
        state['orders'] = []
        events.append({'type': 'pivot', 'target': state['target'], 'channel': state['focus_channel']})
    if state['hiring'] and state['hiring']['ready'] <= month:
        state['hires'].extend([month] * state['hiring']['count'])
        events.append({'type': 'hire_start', 'count': state['hiring']['count']})
        state['hiring'] = None
    runway = state['dashboard'].get('runway')
    if state['hires'] and runway is not None and runway < 2:
        state['hires'].pop()
        events.append({'type': 'layoff', 'count': 1})
    if action.hire and state['hiring'] is None and (runway is None or runway >= 2):
        state['hiring'] = {'ready': month + int(rng.integers(1, 3)), 'count': action.hire}
        events.append({'type': 'hire_open', **state['hiring']})
    if action.apply_grant and state['grant'] is None and card.grant_eligible and month <= 2:
        deadline = TIPS_DEADLINE if tips_recommended else PACKAGE_DEADLINE
        source = TIPS_SOURCE if tips_recommended else PACKAGE_SOURCE
        state['grant'] = dict(remaining=40.0 if tips_recommended else 24.0, status='preparing',
                              deadline=deadline.isoformat(), tips=tips_recommended, source_url=source)
        events.append({'type': 'grant_preparation', 'deadline': deadline.isoformat(),
                       'program': 'TIPS' if tips_recommended else '초기창업패키지',
                       'source_url': source, 'is_estimate': True})
    return events


def round_count(value, rng):
    return math.floor(value + rng.random())


def ops_work(state, week, month, fraction):
    tasks = [{'kind': t.kind, 'due': t.due.isoformat(), 'hours': t.hours, 'source_url': t.source_url,
              'is_estimate': True} for t in week.tasks]
    end = week.days[-1]
    stamp = end.toordinal()
    previous = state['backlog'].get('ops_tasks', [])
    waiting = {task['kind'] for task in previous}
    if 'invoice' not in waiting and (sum(state['active']) or state['orders']):
        tasks.append({'kind': 'invoice', 'hours': 2.0 * fraction, 'due': end.isoformat()})
    if 'collections' not in waiting and any(r['due'] <= stamp for r in state['receivables']):
        tasks.append({'kind': 'collections', 'hours': 4.0 * fraction, 'due': end.isoformat()})
    grant = state['grant']
    if (grant and grant['status'] == 'preparing' and 'grant_application' not in waiting
            and week.days[0].isoformat() <= grant['deadline']):
        tasks.append({'kind': 'grant_application', 'hours': min(8.0, grant['remaining']),
                      'due': grant['deadline'], 'source_url': grant['source_url'], 'is_estimate': True})
    if grant and grant['status'] == 'selected' and month >= grant['agreement_month'] and 'grant_agreement' not in waiting:
        tasks.append({'kind': 'grant_agreement', 'hours': 8.0, 'due': end.isoformat()})
    if grant and grant['status'] == 'funded':
        if (month in (grant['paid_month'] + 3, grant['paid_month'] + 6)
                and grant.get('last_report_month') != month and 'grant_reporting' not in waiting):
            tasks.append({'kind': 'grant_reporting', 'hours': 6.0, 'due': end.isoformat()})
    return previous + tasks


def complete_ops(state, tasks, hours, week, month, rng, env, events):
    pending = []
    complete = set()
    vat_paid = corporate_paid = payroll_paid = grant_income = 0.0
    stamp = week.days[-1].toordinal()
    year = week.days[-1].year
    for task in tasks:
        done = min(hours, task['hours'])
        hours -= done
        remaining = task['hours'] - done
        kind = task['kind']
        if kind == 'grant_application':
            state['grant']['remaining'] -= done
        if remaining > 1e-7:
            pending.append(task | {'hours': remaining})
            continue
        complete.add(kind)
        due = date.fromisoformat(task['due'])
        if kind == 'vat':
            quarter = due.year * 4 + (due.month - 1) // 3 - 1
            vat_paid += state['vat'].pop(str(quarter), 0.0)
        elif kind == 'corporate_tax':
            corporate_paid += max(0.0, state['annual_profit'].get(str(year - 1), 0)) * 0.10
        elif kind == 'insurance':
            payroll_paid += state['payroll_due']
            state['payroll_due'] = 0.0
        elif kind == 'withholding':
            payroll_paid += state['withholding_due']
            state['withholding_due'] = 0.0
        elif kind == 'grant_application':
            grant = state['grant']
            if grant['remaining'] <= 1e-7 and grant['status'] == 'preparing':
                selected = rng.random() < env['grant_win_rate_estimate']
                grant['status'] = 'selected' if selected else 'rejected'
                lag = env['tips_lead_time_months'] if grant['tips'] else env['grant_first_cash_lag_months']
                lag = max(1, round_count(lag, rng))
                grant['due'] = month + lag
                grant['agreement_month'] = month + max(1, lag - 1)
                events.append({'type': 'grant_application', 'selected': selected,
                               'possible_cash_month': grant['due'], 'is_estimate': True,
                               'source_url': grant['source_url']})
        elif kind == 'grant_agreement':
            state['grant']['status'] = 'contracted'
            events.append({'type': 'grant_agreement'})
        elif kind == 'grant_reporting':
            state['grant']['last_report_month'] = month
            events.append({'type': 'grant_reporting'})
    grant = state['grant']
    if grant and grant['status'] == 'preparing' and week.days[-1].isoformat() >= grant['deadline']:
        grant['status'] = 'missed'
        pending = [task for task in pending if task['kind'] != 'grant_application']
        events.append({'type': 'grant_deadline_missed'})
    if grant and grant['status'] == 'contracted' and month >= grant['due'] and week.work_days:
        grant['status'] = 'funded'
        grant['paid_month'] = month
        # TIPS 선지급분은 가상 월별 R&D 배정액으로 제한한다.
        grant_income = env['tips_rnd_max'] / 24 if grant['tips'] else env['chp_avg_grant_2026']
        events.append({'type': 'grant_received', 'amount': grant_income,
                       'source_url': grant['source_url'], 'is_estimate': True})
    return pending, complete, vat_paid, corporate_paid, payroll_paid, grant_income


def weekly_funnel(card, state, audience, budgets, unit_costs, worked, week, month, fraction,
                  multiplier, market_factor, selling, churn_rate, rng, env):
    stamp = week.days[-1].toordinal()
    year_month = week.days[-1].month
    b2b_season = (env['season_jan_feb_b2b_mult'] if year_month <= 2 else
                  env['season_dec_b2b_budget_mult'] if year_month >= 11 else 1)
    seasonal = getattr(card, 'monthly_seasonality', None)
    if isinstance(seasonal, list) and len(seasonal) == 12:
        value = seasonal[year_month - 1]
        if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
            market_factor *= value
    if week.holiday_days:
        b2b_season *= env['season_holiday_b2b_mult']
    limits = defaultdict(int)
    for order in state['orders']:
        limits[order['group']] += order['count']
    available = [max(0, int(person['size']) - state['earned'][i] - state['expired'][i] - limits[i])
                 for i, person in enumerate(audience)]
    target = state['target']
    prospect = [n if target is None or p['segment'] == target else 0 for n, p in zip(available, audience)]
    exposure = np.zeros(len(audience))
    organic = 6 * worked['sales'] + 4 * worked['marketing']  # 추정. 시간당 상담 후보 접점.
    weights = np.array(prospect, dtype=float)
    exposure += organic * weights / (sum(weights) or 1)
    for channel, budget, cost in zip(card.channels, budgets, unit_costs):
        weights = np.array([n * (1 if not p['preferred'] or channel.name in p['preferred']
                                 else env['nonpreferred_channel_weight']) for n, p in zip(prospect, audience)])
        exposure += (budget / cost) * weights / (sum(weights) or 1)
    cap = worked['sales'] * env['sales_meetings_per_fte'] / env['person_hours_month']
    meetings_left = round_count(cap, rng)
    calibration = card.conversion_calibration
    if calibration is None:
        calibration = env['conversion_calibration']
    metrics = {key: 0 for key in ('reach', 'interest', 'trials', 'meetings', 'purchases', 'churn')}
    metrics.update(churn_reason='', capacity_pressure=False, missed_demand=0)
    overload = state['support_backlog'] / max(1.0, state['support_backlog'] + worked['support'])
    reason_weights = defaultdict(float)
    for i in rng.permutation(len(audience)):
        i = int(i)
        person = audience[i]
        reached = min(prospect[i], round_count(exposure[i] * (b2b_season if person['b2b'] else 1), rng))
        lead_p = min(1.0, env['landing_cvr_lead'] * market_factor)
        interest = int(rng.binomial(reached, lead_p))
        trials = int(rng.binomial(interest, person['trial']))
        meetings = min(meetings_left, trials) if person['b2b'] and selling else 0
        meetings_left -= meetings
        served = meetings if person['b2b'] else (trials if selling else 0)
        purchase = person['purchase'] if person['purchase'] is not None else env['meeting_to_purchase_rate']
        price, wtp = state['price'], person['wtp']
        price_fit = wtp / (wtp + price) if (wtp + price) else 1.0
        orders = int(rng.binomial(served, min(1.0, purchase * calibration * price_fit * multiplier)))
        if orders:
            state['orders'].append({'group': i, 'count': orders,
                                    'due': stamp + person['sale_lag'] * DAYS_PER_MODEL_MONTH})
        hazard = min(1.0, churn_rate * person['churn'] + env['support_churn_penalty'] * overload)
        churn = int(rng.binomial(state['active'][i], 1 - (1 - hazard) ** fraction))
        state['active'][i] -= churn
        for reason, weight in person['reasons'].items():
            reason_weights[reason] += churn * weight
        missed = int(rng.binomial(max(0, available[i] - reached),
                                 min(1.0, env.get('monthly_hidden_demand_share', 0.02) * fraction)))
        unserved = max(0, trials - served)
        state['expired'][i] += min(available[i] - orders, missed + unserved)
        metrics['missed_demand'] += min(available[i] - orders, missed + unserved)
        metrics['reach'] += reached
        metrics['interest'] += interest
        metrics['trials'] += trials
        metrics['meetings'] += meetings
        metrics['churn'] += churn
        metrics['capacity_pressure'] |= bool(selling and person['b2b'] and trials > meetings)
    if metrics['churn']:
        metrics['churn_reason'] = max(reason_weights, key=reason_weights.get, default='')
    purchases = [0] * len(audience)
    keep = []
    for order in state['orders']:
        if not selling or order['due'] > stamp:
            keep.append(order)
            continue
        index, count = order['group'], order['count']
        purchases[index] += count
        state['earned'][index] += count
        if card.pricing.recurring:
            state['active'][index] += count
    state['orders'] = keep
    metrics['purchases'] = sum(purchases)
    return purchases, metrics


def execute_week(state, card, audience, action, scenario, env, samples, week, month, fraction,
                 multiplier, market_factor, blocked, regulation_cost, seed):
    first, end = week.days[0], week.days[-1]
    stamp = end.toordinal()
    rng = rng_for(seed, 4, stamp)
    allocation = action.allocation or get_allocation(state['launched'], env)
    capacity = len(ROLES) * HOURS_PER_DAY * len(week.days)
    requested = {task: max(part * capacity, state['backlog'].get(task, 0))
                 for task, part in allocation.model_dump().items()}
    ops_tasks = ops_work(state, week, month, fraction)
    requested['ops'] = sum(task['hours'] for task in ops_tasks)
    support_needed = sum(n * p['support'] for n, p in zip(state['active'], audience)) * fraction
    support_needed += state['support_backlog']
    hired_support = sum((4 if hired == month else 8) * week.work_days for hired in state['hires'])
    requested['support'] = max(requested['support'], support_needed)
    hired_support = min(hired_support, requested['support'])
    requested['support'] -= hired_support
    productivity = {role: 0.7 if state['burnout'].get(role, 0) >= stamp else 1.0 for role in ROLES}
    roles, worked, deferred = team_plan(requested, week.work_days, productivity)
    worked['support'] += hired_support
    monday_stamp = week.monday.toordinal()
    deadline_pressure = sum(deferred.values()) > 1e-7
    if deadline_pressure and monday_stamp != state['last_overload_week']:
        consecutive = state['last_overload_week'] == monday_stamp - 7
        state['overloaded'] = (state['overloaded'] if consecutive else 0) + 1
        state['last_overload_week'] = monday_stamp
    events = []
    if state['overloaded'] >= 4:
        if rng.random() < 0.30:  # 추정. 누적 과부하로 인한 생산성 저하 확률.
            role = max(roles, key=lambda key: roles[key]['used_hours'])
            state['burnout'][role] = stamp + DAYS_PER_MODEL_MONTH
            events.append({'type': 'burnout', 'role': role, 'productivity': 0.7, 'is_estimate': True})
        state['overloaded'] = 0
    state['support_backlog'] = max(0.0, support_needed - worked['support'])
    ops_pending, completed_ops, vat, corporate, payroll, grant = complete_ops(
        state, ops_tasks, worked['ops'], week, month, rng, env, events
    )
    # 밀린 일부터 다음 주의 역할별 배정 시간 안에서 처리한다.
    state['backlog'] = {key: deferred[key] for key in ('development', 'sales', 'marketing')}
    state['backlog']['ops_tasks'] = ops_pending
    pivoting = state['pivot_hours'] > 0
    state['pivot_hours'] = max(0.0, state['pivot_hours'] - worked['development'])
    state['development'] += worked['development']
    if (week.work_days and not state['launched'] and not blocked and month > card.regulation.launch_delay_months
            and state['development'] >= samples['required_hours']):
        state['launched'] = True
        events.append({'type': 'launch'})
    selling = state['launched'] and not blocked and not pivoting and week.work_days > 0
    channel_names = [channel.name for channel in card.channels]
    focus = channel_names.index(state['focus_channel']) if state['focus_channel'] is not None else None
    budgets = channel_plan(card, action, state['cash'], scenario.capital, allocation, env, focus)
    scale = min(1.0, worked['marketing'] / requested['marketing']) if requested['marketing'] else 0.0
    budgets = budgets * fraction * scale
    for i, channel in enumerate(card.channels):
        if not selling or month <= channel.lag_months:
            budgets[i] = 0
    cost_factor = env['channel_shock_cost_multiplier'] if month <= state['channel_shock_until'] else 1.0
    unit_costs = [max(1e-9, value * samples['reference_conversion'] * cost_factor) for value in samples['cac']]
    purchases, metrics = weekly_funnel(card, state, audience, budgets, unit_costs, worked, week,
                                       month, fraction, multiplier, market_factor, selling,
                                       samples['churn'], rng, env)
    fees = revenue = one_time = 0.0
    delayed = []
    collections = 0.0
    has_collection_work = any(task['kind'] == 'collections' for task in ops_tasks)
    for item in state['receivables']:
        if item['due'] <= stamp and 'collections' in completed_ops:
            collections += item['amount']
        else:
            delayed.append(item)
    for i, (person, new) in enumerate(zip(audience, purchases)):
        upfront = new * (card.pricing.setup_fee_krw + (0 if card.pricing.recurring else state['price']))
        subscription = state['active'][i] * state['price'] * fraction if card.pricing.recurring else 0
        invoice = upfront + subscription
        revenue += invoice
        one_time += upfront
        fees += invoice * person['fee_rate']
        if invoice:
            lag = person['collection_lag']
            can_issue = 'invoice' in completed_ops or not any(t['kind'] == 'invoice' for t in ops_tasks)
            if lag == 0 and can_issue and week.work_days and not has_collection_work:
                collections += invoice
            else:
                delayed.append({'due': stamp + max(1, lag * DAYS_PER_MODEL_MONTH), 'amount': invoice})
    state['receivables'] = delayed
    cogs = revenue * (1 - samples['margin'])
    quarter = str(end.year * 4 + (end.month - 1) // 3)
    state['vat'][quarter] = state['vat'].get(quarter, 0.0) + revenue * env['vat_rate']
    wage = (4 + len(state['hires'])) * samples['monthly_salary'] * fraction
    social = wage * env['emp_total_social_rate_2027']
    withholding = wage * 0.03  # 추정. 총급여에서 분리해 다음 달 납부.
    # 당월분 발생액은 월말에 납부 대기 잔액으로 이체한다.
    state['social_accrued'] = state.get('social_accrued', 0.0) + social
    state['withholding_accrued'] = state.get('withholding_accrued', 0.0) + withholding
    ad_spend = float(sum(budgets))
    overhead = cogs + fees + ad_spend + samples['fixed_cost'] * fraction + regulation_cost
    reserve = wage * env['retirement_accrual_rate']
    profit = revenue - overhead - wage - social - reserve
    annual_key = str(end.year)
    state['annual_profit'][annual_key] = state['annual_profit'].get(annual_key, 0.0) + profit
    cash_flow = collections * (1 + env['vat_rate']) + grant - overhead - wage + withholding - reserve - vat - corporate - payroll
    state['cash'] += cash_flow
    if state['cash'] < 0:
        state['failed'] = True
        state['failure_month'] = month
        events.append({'type': 'failure', 'cause': 'cash_exhausted'})
    metrics.update(cash=state['cash'], revenue=revenue, one_time_revenue=one_time, collections=collections,
                   ad_spend=ad_spend, grant_income=grant, operating_profit=profit, net_cash_flow=cash_flow,
                   vat_paid=vat, payroll_tax_and_insurance_paid=payroll, corporate_tax_paid=corporate,
                   support_backlog_hours=state['support_backlog'], customers=sum(state['active']),
                   mrr=sum(state['active']) * state['price'] if card.pricing.recurring else 0.0,
                   pipeline=sum(order['count'] for order in state['orders']),
                   development_hours=state['development'], failed=state['failed'])
    return dict(monday=week.monday.isoformat(), friday=week.friday.isoformat(),
                work_start=first.isoformat(), metrics_date=end.isoformat(), month=month,
                plan=dict(team_note=state['team_note'], previous_dashboard=state['dashboard'],
                          roles=roles, hired_support_hours=hired_support, requests=requested,
                          operations=ops_tasks, deferred=deferred),
                execution=dict(worked=worked, holiday_days=week.holiday_days, working_days=week.work_days,
                               calendar_source_url=CALENDAR_SOURCE[end.year],
                               conversion_multiplier=multiplier, events=events),
                metrics=metrics)


def sample_inputs(card, personas, scenario, seed, env):
    rng = rng_for(seed, 1)
    audience = prepare_audience(card, personas, env, rng)
    fixed_cost = card.monthly_fixed_cost_krw
    if fixed_cost is None:
        fixed_cost = sum(env[key] for key in ('bookkeeping_monthly', 'virtual_office_monthly',
                                             'saas_tools_monthly', 'office_monthly_krw'))
    return audience, dict(
        monthly_salary={'A': env['min_wage_monthly_2027'], 'B': env['salary_b_krw'],
                        'C': env['salary_c_krw']}[scenario.salary],
        fixed_cost=fixed_cost, churn=draw(rng, card.monthly_churn), margin=draw(rng, card.gross_margin),
        required_hours=draw(rng, card.mvp_months) * 4 * env['person_hours_month'] * env['pre_mvp_development_share'],
        reference_conversion=env['landing_cvr_lead'] * env['default_trial_probability'] *
        env['meeting_to_purchase_rate'] * env['conversion_calibration'],
        cac=[draw(rng, c.cac_krw) for c in card.channels],
    )
