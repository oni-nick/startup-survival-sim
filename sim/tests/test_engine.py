import json
from pathlib import Path

import pytest

from sim.engine import Scenario, simulate
from sim.schema import IdeaCard, Persona, Playbook, read_yaml


FIXTURE = Path(__file__).parent / 'fixtures' / 'sample.yaml'


@pytest.fixture
def card():
    return IdeaCard.model_validate(read_yaml(FIXTURE))


def test_valid_card_and_invalid_triangles(card):
    assert card.id == '57-k1'
    data = card.model_dump()
    data['gross_margin'] = [0.9, 0.5, 0.7]
    with pytest.raises(ValueError):
        IdeaCard.model_validate(data)


def test_zero_customers_only_fixed_cost(card):
    empty = card.model_copy(update={'channels': []})
    rows = simulate(empty, Scenario(50_000_000, 'C'), seed=1, grants_enabled=False)
    previous_cash = 50_000_000
    for row in rows:
        assert row['customers'] == row['revenue'] == 0
        assert row['cash'] == pytest.approx(previous_cash - row['fixed_cost'])
        previous_cash = row['cash']


def test_double_price_reduces_conversion(card):
    segment = card.segments[0].model_copy(update={'kind': 'b2c'})
    card = card.model_copy(update={'segments': [segment]})
    price = card.pricing.model_copy(update={'price_krw_month': 80000})
    expensive = card.model_copy(update={'pricing': price})
    scenario = Scenario(50_000_000, 'C')
    baseline, higher = [simulate(c, scenario, seed=17, months=1)[0] for c in (card, expensive)]
    assert baseline['reach'] == higher['reach']
    assert baseline['purchases'] > higher['purchases']


def test_same_seed_same_log(card):
    scenario = Scenario(50_000_000, 'A')
    assert simulate(card, scenario, seed=17) == simulate(card, scenario, seed=17)


def test_common_macro_sequence(card):
    env = {'annual_downturn_probability': 0.8, 'annual_channel_shock_probability': 0.8}
    macros = []
    for seed, capital in ((17, 50_000_000), (100017, 300_000_000)):
        rows = simulate(card, Scenario(capital, 'C'), seed=seed, common_seed=17, env=env, grants_enabled=False)
        macros.append([(row['month'], event['type']) for row in rows for event in json.loads(row['events'])
                       if event['type'] in {'downturn', 'channel_cost_shock'}])
    assert macros[0] == macros[1] and macros[0]


def test_mvp_and_sales_capacity_preserve_waitlist(card):
    deferred = card.model_copy(update={'mvp_months': (2, 2, 2)})
    env = {'sales_meetings_per_fte': 1}
    first, launch, later = simulate(deferred, Scenario(50_000_000, 'C'), seed=17, months=3, env=env)
    assert not first['launched'] and first['purchases'] == first['revenue'] == 0 and first['pipeline'] > 0
    assert launch['launched'] and launch['capacity_pressure'] and launch['pipeline'] >= first['pipeline']
    assert later['meetings'] <= 2


def test_collection_vat_and_failure(card):
    persona = Persona(segment='소기업', id='p', payment_method='invoice', collection_lag_months=2)
    scenario = Scenario(50_000_000, 'C')
    first, second, third = simulate(card, scenario, seed=17, months=3, personas=[persona])
    assert first['revenue'] > 0
    assert first['collections'] == second['collections'] == 0
    assert third['collections'] == pytest.approx(first['revenue'])
    assert third['vat_paid'] == pytest.approx(0.1 * sum(r['revenue'] for r in (first, second, third)))
    empty = card.model_copy(update={'channels': []})
    rows = simulate(empty, Scenario(0, 'A'), seed=1)
    assert len(rows) == 1 and rows[-1]['failed']


def test_policy_wins_delayed_grant_and_can_disable_it(card):
    book = Playbook(rules=[{'condition': {'month': {'eq': 1}}, 'action': {'apply_grant': True}}])
    env = {'grant_win_rate_estimate': 1, 'grant_first_cash_lag_months': 2, 'chp_avg_grant_2026': 1_000_000}
    scenario = Scenario(50_000_000, 'C')
    enabled = simulate(card, scenario, seed=17, months=3, playbook=book, env=env)
    disabled = simulate(card, scenario, seed=17, months=3, playbook=book, env=env, grants_enabled=False)
    assert [r['grant_income'] for r in enabled] == [0, 0, 1_000_000]
    assert [r['grant_income'] for r in disabled] == [0, 0, 0]
