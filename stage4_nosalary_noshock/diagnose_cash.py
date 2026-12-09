import numpy as np, yaml, pandas as pd, json
import sim.engine as E
from pathlib import Path
from sim.schema import load_inputs
from sim.run import idea_index
from sim.team_run import SNAP, OUT
E.monthly_hazard = lambda a: 0.0
team = yaml.safe_load((OUT/'team_profile.yaml').read_text(encoding='utf8'))['parameters']
hours = 412
sc = E.Scenario(5_000_000, 'A')
for key in ('235','233','178','185'):
    card, people, book = load_inputs(SNAP/'ideas_calibrated'/f'{key}.yaml', SNAP)
    agg = []
    for rep in range(100):
        log = E.simulate(card, sc, 1000*idea_index(key)+rep, common_seed=rep, months=18, personas=people, playbook=book, policy='rule', shocks=(), team_hours=hours, unpaid_months=18, zero_revenue_runway=None, grants_enabled=False)
        end = log[-1]
        agg.append(dict(end_month=end['month'], failed=end['failed'], cause=end['failure_cause'], coll=sum(r['collections'] for r in log), fixed=sum(r['fixed_cost'] for r in log), ads=sum(r['ad_spend'] for r in log), cogs=sum(r['cogs'] for r in log), fees=sum(r['fees'] for r in log), vat=sum(r['vat_paid'] for r in log), launched=any(r['launched'] for r in log), first=next((r['month'] for r in log if r['collections']>0), None)))
    df = pd.DataFrame(agg)
    print(key, card.name, 'fixed/mo', round(df.fixed.sum()/df.end_month.sum()), 'median end_month', df.end_month.median(), 'launched', df.launched.mean())
    print(df[['coll','fixed','ads','cogs','fees','vat']].median().round(0).to_dict(), df.cause.value_counts().to_dict(), 'first med', df['first'].median())
