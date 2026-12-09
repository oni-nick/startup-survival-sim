import pandas as pd, sys
pd.set_option('display.width',250); pd.set_option('display.max_columns',30)
d = sys.argv[1]
old = pd.read_csv('stage4/final_ranking.csv', dtype={'id':str}); new = pd.read_csv(d+'/final_ranking.csv', dtype={'id':str})
cols = ['rank','id','name','Final','Sim_team','Fit','primary_survival_prob','primary_mrr_18_p10','primary_mrr_18_p50','primary_mrr_18_p90','primary_paid_by_month3']
for label, df in (('OLD', old), ('NEW', new)):
    print(label); print(df[cols].head(10).round(3).to_string(index=False))
m = old[['id','name','rank','Final']].merge(new[['id','rank','Final','primary_survival_prob','primary_mrr_18_p50','primary_first_revenue_prob']], on='id', suffixes=('_old','_new'))
m['move'] = m.rank_old - m.rank_new
print(m.sort_values('move', ascending=False).head(6).round(3).to_string(index=False))
print(m.sort_values('move').head(6).round(3).to_string(index=False))
for mode in ('secondary','tips_conditional'):
    print(mode, 'NEW'); print(new.sort_values(mode+'_Final', ascending=False)[['id','name',mode+'_Final',mode+'_Sim_team',mode+'_survival_prob',mode+'_mrr_18_p50']].head(3).round(3).to_string(index=False))
    print(mode, 'OLD'); print(old.sort_values(mode+'_Final', ascending=False)[['id','name',mode+'_Final',mode+'_survival_prob']].head(3).round(3).to_string(index=False))
print('survival>0 count new', (new.primary_survival_prob>0).sum(), 'max', new.primary_survival_prob.max(), 'mrr p50>0', (new.primary_mrr_18_p50>0).sum(), 'first_rev mean', new.primary_first_revenue_prob.mean(), 'old', old.primary_first_revenue_prob.mean())
print('tie_flag new', new.tie_flag.sum(), 'Final top3 gap', new.Final.iloc[0]-new.Final.iloc[2])
