import json
from pathlib import Path

import pytest

from sim import engine
from sim.schema import IdeaCard, Playbook, read_yaml


@pytest.fixture
def card():
    return IdeaCard.model_validate(read_yaml(Path(__file__).parent / 'fixtures' / 'sample.yaml'))


CALM = {'annual_downturn_probability': 0, 'annual_channel_shock_probability': 0,
        'annual_platform_free_probability': 0, 'annual_new_entrants': 0}
SCENARIO = engine.Scenario(100_000_000, 'C')


@pytest.mark.parametrize('kind,conversion,cost', [
    ('recession', .7, 1.4), ('platform_entry', .7, 1),
    ('channel_cost', 1, 2), ('channel_block', 1, None),
])
def test_scheduled_shocks_apply_to_every_idea(card, kind, conversion, cost):
    shock = engine.Shock(kind, month=2, duration=1)
    for seed in (17, 1017):
        rows = engine.simulate(card, SCENARIO, seed, months=3, policy='rule', shocks=[shock], env=CALM)
        events = [json.loads(row['events']) for row in rows]
        assert [i for i, batch in enumerate(events, 1)
                if any(e.get('shock') == kind for e in batch)] == [2]
        funnel = next((e for e in events[1] if e['type'] == 'channel_funnel'), None)
        if cost is None:
            assert funnel is None and rows[1]['ad_spend'] == 0
        else:
            assert funnel['cost_multiplier'] == cost
            assert funnel['conversion_multiplier'] == pytest.approx(conversion)


def test_missed_demand_exits_the_market_and_is_not_a_pipeline(card):
    segment = card.segments[0].model_copy(update={'population': 100, 'reachable_share': 1})
    card = card.model_copy(update={'segments': [segment], 'channels': []})
    rows = engine.simulate(card, SCENARIO, 17, policy='rule', months=4,
                           env=CALM | {'monthly_hidden_demand_share': 1})
    assert [row['missed_demand'] for row in rows] == [100, 0, 0, 0]
    assert all(row['pipeline'] == row['reach'] == 0 for row in rows)
    assert rows[-1]['remaining_market'] == 0


def test_main_channel_block_keeps_secondary_channel_available(card):
    secondary = card.channels[0].model_copy(update={'name': '직접 영업', 'budget_share': .5})
    card = card.model_copy(update={'channels': [card.channels[0], secondary]})
    row = engine.simulate(card, SCENARIO, 17, policy='rule', months=1,
                          shocks=[engine.Shock('channel_block', 1)], env=CALM)[0]
    funnels = [event for event in json.loads(row['events']) if event['type'] == 'channel_funnel']
    assert [(event['channel'], event['cost_multiplier']) for event in funnels] == [('직접 영업', 1)]
    assert row['ad_spend'] > 0


def test_recession_reduces_conversion_per_visit_and_raises_expected_cac(card):
    card = card.model_copy(update={'monthly_ad_budget_krw': 100_000})
    options = dict(months=1, policy='rule', env=CALM)
    normal = engine.simulate(card, SCENARIO, 17, **options)[0]
    recession = engine.simulate(card, SCENARIO, 17, shocks=[engine.Shock('recession', 1)], **options)[0]
    normal_rate = normal['interest'] / normal['reach']
    recession_rate = recession['interest'] / recession['reach']
    assert recession_rate / normal_rate == pytest.approx(.7, rel=.02)
    assert normal['interest'] / recession['interest'] == pytest.approx(1.4, rel=.02)


def test_unserved_observed_demand_is_not_retained_as_a_waitlist(card):
    rows = engine.simulate(card, SCENARIO, 17, months=2, policy='rule',
                           env=CALM | {'sales_meetings_per_fte': 0, 'monthly_hidden_demand_share': 0})
    assert all(row['trials'] > 0 and row['capacity_pressure'] for row in rows)
    assert all(row['pipeline'] == row['meetings'] == row['purchases'] == 0 for row in rows)
    assert rows[0]['missed_demand'] == pytest.approx(rows[0]['trials'], abs=1)
    assert rows[0]['remaining_market'] - rows[1]['remaining_market'] == rows[1]['missed_demand']


def test_hidden_demand_is_never_available_to_playbook():
    with pytest.raises(ValueError):
        Playbook(rules=[{'condition': {'true_demand': 100}, 'action': {'pivot': True}}])


def test_quarterly_pivot_uses_development_capacity_and_loses_customers(card):
    card = card.model_copy(update={'monthly_ad_budget_krw': 5_000_000})
    book = Playbook(rules=[
        {'condition': {'month': {'gte': 2}}, 'action': {'pivot': True, 'price_krw_month': 35000}},
    ])
    options = dict(policy='playbook', playbook=book, env=CALM | {
        'sales_meetings_per_fte': 300, 'meeting_to_purchase_rate': 1,
    }, months=5)
    allowed = engine.simulate(card, SCENARIO, 17, **options)
    forbidden = engine.simulate(card, SCENARIO, 17, pivot_allowed=False, **options)
    events = [(r['month'], e) for r in allowed for e in json.loads(r['events']) if e['type'] == 'pivot']
    assert len(events) == 1 and events[0][0] == 3
    event = events[0][1]
    assert 4 <= event['development_weeks'] <= 8
    assert event['customers_lost'] > 0
    assert allowed[2]['purchases'] == 0 and allowed[2]['price_krw_month'] == 35000
    assert all(r['price_krw_month'] == 40000 for r in forbidden)
    assert engine.pivot_option_value(card, SCENARIO, [17], **options) == (
        float(allowed[-1]['cash'] > 0) - float(forbidden[-1]['cash'] > 0)
    )


def test_oracle_avoids_blocked_channel_and_unprofitable_spend(card):
    options = dict(months=1, env=CALM)
    blocked = engine.Shock('channel_block', month=1)
    row = engine.simulate(card, SCENARIO, 17, policy='oracle', shocks=[blocked], **options)[0]
    assert row['ad_spend'] == 0
    empty = card.model_copy(update={'segments': [card.segments[0].model_copy(update={'population': 0})]})
    assert engine.simulate(empty, SCENARIO, 17, policy='oracle', **options)[0]['ad_spend'] == 0


@pytest.mark.parametrize('event,cause', [
    ({'type': 'price_cut'}, 'competitor_price_cut'),
    ({'type': 'platform_free'}, 'platform_entry'),
    ({'type': 'channel_cost_shock'}, 'channel_cost'),
    ({'type': 'grant_application', 'selected': False}, 'grant_rejected'),
    ({'type': 'team_departure'}, 'team_burnout'),
    ({'type': 'regulation'}, 'regulation'),
])
def test_failure_autopsy_uses_event_history(event, cause):
    rows = [{'month': 1, 'events': json.dumps([event])},
            {'month': 2, 'failed': True, 'cash': -1, 'events': '[]'}]
    result = engine.classify_failure(rows)
    assert result['primary'] == cause
    assert 'weak_demand' in result['contributors']


def test_failure_autopsy_distinguishes_collection_and_churn():
    row = {'month': 1, 'failed': True, 'cash': -10, 'accounts_receivable': 11,
           'churn': 8, 'purchases': 1, 'customers': 2, 'events': '[]'}
    assert engine.classify_failure([row]) == {'primary': 'collection_delay', 'contributors': ['churn']}
    assert engine.classify_failure([row | {'failed': False}]) is None


def test_failure_autopsy_treats_sustained_overload_as_burnout_risk():
    rows = [{'month': month, 'support_overload': .8, 'events': '[]'} for month in (1, 2, 3)]
    rows[-1].update(failed=True, cash=-100)
    assert engine.classify_failure(rows) == {'primary': 'weak_demand', 'contributors': ['team_burnout']}


def test_extended_failure_writes_primary_and_contributing_causes(card):
    card = card.model_copy(update={'regulation': card.regulation.model_copy(update={'gate': 'blocked'})})
    row = engine.simulate(card, engine.Scenario(0, 'A'), 17, policy='rule',
                          grants_enabled=False, env=CALM)[0]
    assert row['failed'] and row['failure_cause'] == 'regulation'
    assert json.loads(row['failure_contributors']) == ['weak_demand']
    assert json.loads(row['events'])[-1] == {
        'type': 'failure', 'cause': 'regulation', 'contributors': ['weak_demand'],
    }
