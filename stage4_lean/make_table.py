import pandas as pd
pd.set_option('display.width',300); pd.set_option('display.max_colwidth',45); pd.set_option('display.max_rows',40)
new = pd.read_csv('stage4_lean/final_ranking.csv', dtype={'id':str})
prev = pd.read_csv('stage4_nosalary_noshock/final_ranking.csv', dtype={'id':str})[['id','rank']].rename(columns={'rank':'prev_rank'})
desc = pd.read_csv('stage1/shortlist.csv', dtype={'id':str})[['id','one_line_ko']]
d = new.merge(prev, on='id').merge(desc, on='id', how='left').sort_values('rank')
d['mrr_p50_manwon'] = d.primary_mrr_18_p50/10000
d['surv_pct'] = d.primary_survival_prob*100
d['paid3_pct'] = d.primary_paid_by_month3*100
print(d[['rank','id','name','one_line_ko','Final','Sim_team','surv_pct','paid3_pct','mrr_p50_manwon','prev_rank','tie_flag']].round(2).to_string(index=False))
for mode in ('secondary','tips_conditional'):
    print(mode); print(new.sort_values(mode+'_Final', ascending=False)[['id','name',mode+'_Final',mode+'_survival_prob']].head(3).round(2).to_string(index=False))
