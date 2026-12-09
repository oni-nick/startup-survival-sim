import pandas as pd, json, numpy as np
import sim.engine as E
from pathlib import Path
from sim.schema import load_inputs
from sim.run import idea_index
E.monthly_hazard = lambda a: 0.0
orig = E.channel_plan
SNAP = Path('stage3/config_snapshot/w39')
keys = list(pd.read_csv('stage4_lean/final_ranking.csv', dtype={'id':str}).sort_values('rank').id.head(5)) + ['233']
for mode in ('nosalary', 'lean'):
    E.channel_plan = orig if mode == 'nosalary' else (lambda *a, **k: orig(*a, **k) * 0.5)
    for key in keys:
        card, people, book = load_inputs(SNAP/'ideas_calibrated'/f'{key}.yaml', SNAP)
        env = None if mode == 'nosalary' else {'saas_tools_monthly': {'value': 50000}}
        rows = []
        for rep in range(100):
            log = E.simulate(card, E.Scenario(5_000_000,'A'), 1000*idea_index(key)+rep, common_seed=rep, months=18, personas=people, playbook=book, policy='rule', shocks=(), team_hours=412, unpaid_months=18, zero_revenue_runway=None, grants_enabled=False, env=env)
            dead = [r['month'] for r in log if r['failed']]
            rows.append(dict(fail_month=dead[0] if dead else np.nan, failed=bool(dead), fixed=log[0]['fixed_cost'], ad=sum(r['ad_spend'] for r in log), coll=sum(r['collections'] for r in log), months=len(log), mrr18=log[-1]['mrr'] if not dead else 0))
        df = pd.DataFrame(rows)
        fm = df.fail_month.dropna()
        print(mode, key, card.name, 'fixed/mo', round(df.fixed.mean()), 'ad/run', round(df.ad.mean()), 'coll/run', round(df.coll.mean()), 'failed%', round(df.failed.mean()*100), 'fail_month median(failed only)', fm.median() if len(fm) else None, 'q', list(fm.quantile([.1,.9])) if len(fm) else None, 'mrr18 median', round(df.mrr18.median()))
