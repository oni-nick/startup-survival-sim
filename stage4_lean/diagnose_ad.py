import pandas as pd, json, numpy as np
import sim.engine as E
from pathlib import Path
from sim.schema import load_inputs
from sim.run import idea_index
E.monthly_hazard = lambda a: 0.0
orig = E.channel_plan
SNAP = Path('stage3/config_snapshot/w39')
for mode in ('nosalary', 'lean'):
    E.channel_plan = orig if mode == 'nosalary' else (lambda *a, **k: orig(*a, **k) * 0.5)
    for key in ('235','220'):
        card, people, book = load_inputs(SNAP/'ideas_calibrated'/f'{key}.yaml', SNAP)
        env = None if mode == 'nosalary' else {'saas_tools_monthly': {'value': 50000}}
        per, end_mrr, deaths = [], [], []
        for rep in range(100):
            log = E.simulate(card, E.Scenario(5_000_000,'A'), 1000*idea_index(key)+rep, common_seed=rep, months=18, personas=people, playbook=book, policy='rule', shocks=(), team_hours=412, unpaid_months=18, zero_revenue_runway=None, grants_enabled=False, env=env)
            per += [r['ad_spend'] for r in log]
            end_mrr.append(log[-1]['mrr'])
        print(mode, key, card.name, 'ad per simulated month', round(np.mean(per)), 'median', round(np.median(per)), 'ledger mrr at last row median', round(np.median(end_mrr)))
