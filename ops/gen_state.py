"""Generates plan/state.json (run once; the runner owns state afterwards)."""
import json, sys

SOL, ASTRA = "gpt-6.2-sol", "gpt-6.2-astra"
items = []

def add(id, title, section, inputs, outputs, done_check, checks, deps, model, timeout, search=False, instructions="", stage=None, cp=None):
    items.append(dict(id=id, title=title, section=section, stage=stage, inputs=inputs, outputs=outputs,
                      done_check=done_check, checks=checks, depends_on=deps, model=model,
                      timeout_min=timeout, web_search=search, checkpoint=cp, instructions=instructions,
                      status="todo", attempts=0, last_error=None, started_at=None, finished_at=None))

YC = ["data/yc_fall2026_239.jsonl", "data/yc_fall2026_239.md"]
KR = ["data/kr_sim_params.json", "data/README.md"]
BATCH_COLS = "id,name,kr_customer,kr_version,H1,H2,H3,condition,verdict,S1,S2,S3,S4,objective_score,competitors,rationale,source_urls"

# ---- Stage 1
for b in range(10):
    lo, hi = b * 24, min(b * 24 + 23, 238)
    n = f"{b+1:02d}"
    add(f"W{n}", f"Hard filters H1-H3 + objective scores S1-S4 for companies id {lo}-{hi}", "1-1, 1-2, 1-0 (kr_version line only)", YC + ["data/kr_sim_params.json"],
        [f"stage1/batches/b{n}.csv"], f"batch row count = {hi-lo+1}, no empty rationale",
        [{"type": "csv_rows", "path": f"stage1/batches/b{n}.csv", "exact": hi - lo + 1, "ids_range": [lo, hi], "nonempty": ["id", "verdict", "rationale"]}],
        [], ASTRA, 40, True, stage=1, instructions=f"""Score exactly the companies with id {lo}..{hi} (inclusive) from data/yc_fall2026_239.jsonl. One CSV row per company, UTF-8 (with BOM is fine), columns exactly:
{BATCH_COLS}
- H1/H2/H3 values: 통과 / 조건부 / 탈락 per plan 1-1. verdict per the 1-1 rule. condition = one line for 조건부, else empty.
- S1..S4 integers 1-5 per plan 1-2. objective_score = (S1*0.30+S2*0.20+S3*0.25+S4*0.25)*20 rounded to 1 decimal.
- kr_customer: one-line Korean customer definition. kr_version: one line if a Korean adaptation was used for scoring, else empty.
- competitors: at least 2 domestic competitors or substitutes, separated by ' | '.
- rationale: Korean, 1-2 sentences per score group; mark remembered (unsourced) numbers with 추정.
- source_urls: ' | '-separated URLs for any web-checked facts (empty allowed if all 추정).
- Do NOT apply team filters T1-T4 here (that is W12). Use web search sparingly for regulation/market facts; prefer speed: 24 companies must finish in this session.""")

add("W11", "Korean adaptations (variants) for blocked ideas", "1-0", YC + [f"stage1/batches/b{i:02d}.csv" for i in range(1, 11)],
    ["stage1/variants.csv"], "each variant records original id and what changed",
    [{"type": "csv_rows", "path": "stage1/variants.csv", "min": 1, "nonempty": ["id", "variant_of", "changed"]}],
    [f"W{i:02d}" for i in range(1, 11)], ASTRA, 40, False, stage=1, instructions=f"""Read all batch CSVs. For originals blocked by regulation / offline / US-only market (verdict 탈락 or 조건부 because of those), create up to 2 Korean online/non-regulated variants per plan 1-0 (never for hardware/bio/space/defense). Variant id = '<orig>-k1' / '-k2'.
Write stage1/variants.csv with the same columns as the batches ({BATCH_COLS}) plus: variant_of, changed (Korean: what changed - customer/channel/scope). Score each variant like the batches.""")

add("W12", "Merge, apply T1-T4, sort, consistency re-score of 20, xlsx", "1-2 (consistency), 1-3, 1-4 step 1, 1-5", ["stage1/batches/", "stage1/variants.csv"],
    ["screening/ (code)", "stage1/screening.csv", "stage1/screening.xlsx", "stage1/shortlist_pre.csv", "stage1/consistency.md"],
    "inconsistency <= 15% on the 20 re-scored rows",
    [{"type": "csv_rows", "path": "stage1/screening.csv", "min": 239},
     {"type": "exists", "paths": ["stage1/screening.xlsx", "stage1/consistency.md"]},
     {"type": "csv_rows", "path": "stage1/shortlist_pre.csv", "min": 40}],
    ["W11"], SOL, 50, False, stage=1, instructions="""Write a small screening/ package (merge.py etc., ~300 lines max) that merges batches + variants into stage1/screening.csv (columns from plan 1-5; add variant_of, T1..T4, team_verdict, is_variant). Apply T1-T4 exactly as plan 1-3 defines them (these criteria are in the plan; do not read ops/team_answers.yaml or stage4/).
Consistency: per-sector distribution check, flag same-sector similar ideas differing by >=2 points; re-score 20 random rows (seed 20261209) from scratch yourself and record mismatch rate in stage1/consistency.md (target <=15%; if above, fix the outliers and record what changed).
stage1/shortlist_pre.csv: top 40 eligible rows (통과/조건부 + all T pass) by objective score, with the sector cap rule from 1-4 step 1 and at most 1 variant per original. Columns: rank,id,name,sector,objective_score,is_variant,kr_version. Ranks 1-30 = shortlist candidates, 31-40 = reserves.
stage1/screening.xlsx: screening sheet + shortlist sheet + sector summary sheet (openpyxl).""")

for k in range(6):
    w = 13 + k
    add(f"W{w}", f"Web verification of shortlist candidates rank {k*5+1}-{k*5+5}", "1-4 steps 2-3",
        ["stage1/shortlist_pre.csv", "stage1/screening.csv"] + YC, [f"stage1/verify/b{k+1}.md"],
        "per idea: 3 domestic competitors (name, URL, price), regulation clause, market-size source URL",
        [{"type": "exists", "paths": [f"stage1/verify/b{k+1}.md"], "min_bytes": 2500},
         {"type": "pattern_count", "path": f"stage1/verify/b{k+1}.md", "pattern": "https?://", "min": 15}],
        ["W12"], ASTRA, 50, True, stage=1, instructions=f"""For ranks {k*5+1}..{k*5+5} of stage1/shortlist_pre.csv, use web search (2026 facts) to find: 3 domestic competitors (name, URL, price), the relevant regulation clause (law.go.kr preferred), 1 market-size source, and the YC page customer/price info (yc_url).
Write stage1/verify/b{k+1}.md in Korean: one section per idea with these facts + URLs, a '검증 메모' with revised S1-S4 and why, and 'T1-T4 still pass: yes/no (reason)'. Do NOT edit stage1/screening.csv; W19 applies the changes.""")

add("W19", "Finalize shortlist of 30 (CP1)", "1-4 steps 3-4, 1-5", ["stage1/shortlist_pre.csv", "stage1/screening.csv", "stage1/verify/"],
    ["stage1/shortlist.csv", "stage1/shortlist.md"], "30 ideas + 10 reserves, 3-5 line Korean summaries",
    [{"type": "csv_rows", "path": "stage1/shortlist.csv", "exact": 30, "nonempty": ["rank", "id"]},
     {"type": "exists", "paths": ["stage1/shortlist.md"], "min_bytes": 3000}],
    [f"W{w}" for w in range(13, 19)], ASTRA, 40, False, stage=1, cp="CP1", instructions="""Apply verification memos (revised scores, T1-T4 failures replaced by next reserve). Write stage1/shortlist.csv (exactly 30 rows: rank,id,name,sector,objective_score_verified,is_variant,kr_version,one_line_ko) and stage1/shortlist.md (30 + 10 reserves, 3-5 Korean lines each, mark variants as 변형). If some verify files are missing, use pre-verification scores for those and say so in shortlist.md.""")

# ---- Stage 2
add("W20", "Common engine + tests (sanity checks)", "2-1, 2-4, 2-5, 2-6, 3-1, 3-2", KR + ["plan/execution_plan.md"],
    ["sim/engine.py", "sim/schema.py", "sim/run.py", "sim/params/korea_env.yaml", "sim/tests/"], "sanity tests pass",
    [{"type": "exists", "paths": ["sim/engine.py", "sim/schema.py", "sim/params/korea_env.yaml"]},
     {"type": "pytest", "paths": ["sim/tests"]}],
    [], SOL, 90, False, stage=2, instructions="""Implement the shared Korean-market monthly engine (pure Python + numpy, deterministic per seed, NO LLM/network calls):
- sim/schema.py: pydantic models for the idea card (plan 2-2 YAML; uncertain values are [low, mid, high] triangular), persona file rows (2-3), playbook (2-5 rule policy, condition->action rules). Provide `python -m sim.validate_card <idea_yaml>` (exit 0 valid, 1 invalid) that also validates sim/personas/<id>.jsonl and sim/playbooks/<id>.yaml if present.
- sim/params/korea_env.yaml: plan 2-6 values, preferring data/kr_sim_params.json (keep ids, source_url, is_estimate). Never edit data/ originals.
- sim/engine.py: monthly turn per 3-1 (events, team decision via policy, product progress/MVP, funnel by channel/persona, churn, cash flow incl. salary scenarios A/B/C, 4대보험, VAT quarterly, B2B collection lag, grants as probabilistic delayed inflows with a flag to disable, competitor rules 2-4, team capacity 2-5). Event log per month (for stories later). Failure = cash < 0.
- sim/run.py: `python -m sim.run --ideas shortlist --reps 50 --scenarios all` with common random numbers and seed = 1000*idea_index + rep (map string ids like '57-k1' to a stable integer). Scenarios = capital {5천만,1억,3억} x salary {A,B,C}. Outputs parquet per run under stage3/runs/ (gitignored) + summary CSV with plan 3-3 metrics + Sim score 3-4.
- sim/tests/: sanity tests (0 customers -> cash falls by fixed cost each month; doubling price lowers conversion; same seed = same result; schema validation of a sample card in sim/tests/fixtures/). Keep code simple; ~1,300 lines max.""")

for k in range(6):
    w = 21 + k
    add(f"W{w}", f"Idea cards + personas + playbooks for shortlist rank {k*5+1}-{k*5+5}", "2-2, 2-3, 2-4, 2-5",
        ["stage1/shortlist.csv", "stage1/verify/", "stage1/screening.csv", "sim/schema.py", "sim/params/korea_env.yaml"] + KR,
        ["sim/ideas/{id}.yaml", "sim/personas/{id}.jsonl", "sim/playbooks/{id}.yaml"], "yaml schema check passes",
        [{"type": "per_idea", "source": "stage1/shortlist.csv", "ranks": [k*5+1, k*5+5],
          "files": [{"pattern": "sim/ideas/{id}.yaml"}, {"pattern": "sim/personas/{id}.jsonl", "min_lines": 30}, {"pattern": "sim/playbooks/{id}.yaml"}],
          "validate_cmd": ["-m", "sim.validate_card", "sim/ideas/{id}.yaml"]}],
        ["W19", "W20"], ASTRA, 50, False, stage=2, instructions=f"""For ranks {k*5+1}..{k*5+5} of stage1/shortlist.csv write: the idea card sim/ideas/<id>.yaml (plan 2-2 format, every value with a source URL in sources or marked 추정; reuse verify facts), 30-50 personas sim/personas/<id>.jsonl (plan 2-3 attributes + derived probability params; you play each persona once and convert answers to params; apply the 0.3-0.5 calibration factor rule), 2-4 competitors with rule params (2-4), and the LLM playbook sim/playbooks/<id>.yaml (monthly condition->action rules for the team agent, 2-5; no team info, assume the plan's default 4-person team).
Run `.venv\\Scripts\\python.exe -m sim.validate_card sim/ideas/<id>.yaml` for each and fix until it exits 0. Do not change sim/schema.py; if the schema is truly wrong, record it in ops/decisions.md and conform anyway.""")

add("W27", "Environment validation (CP2)", "2-7", ["sim/", "sim/ideas/", "data/kr_sim_params.json"], ["stage2/env_validation.md"],
    "sanity + historical checks written up",
    [{"type": "exists", "paths": ["stage2/env_validation.md"], "min_bytes": 1500}, {"type": "pytest", "paths": ["sim/tests"]}],
    [f"W{w}" for w in range(21, 27)], SOL, 50, True, stage=2, cp="CP2", instructions="""Run the sanity checks (0 customers -> fixed-cost burn; 2x price -> lower conversion) on real cards, and a historical check: pick 2 domestic successful companies (1 SMB SaaS, 1 B2B SaaS) with public growth figures (web search, cite URLs), build cards for them under stage2/history_cards/, run the engine and compare order of magnitude. Write stage2/env_validation.md in Korean with tables and a one-line verdict. Fix engine bugs you find (sim/ code is shared; keep tests green).""")

# ---- Stage 3 round 1
add("W28", "Round-1 numeric run: 30 ideas x 50 reps x 9 scenarios", "3-2, 3-3, 3-4", ["sim/", "sim/ideas/", "sim/personas/", "sim/playbooks/"],
    ["stage3/summary_v1.csv", "stage3/top10_v1.csv", "stage3/convergence.md"], "convergence check done",
    [{"type": "csv_rows", "path": "stage3/summary_v1.csv", "min": 200},
     {"type": "csv_rows", "path": "stage3/top10_v1.csv", "exact": 10, "nonempty": ["rank", "id"]},
     {"type": "exists", "paths": ["stage3/convergence.md"]}],
    ["W27"], SOL, 90, False, stage=3, instructions="""Run `python -m sim.run --ideas shortlist --reps 50 --scenarios all` (rule policy) plus the playbook policy (10 reps per plan 3-2). Convergence: if survival differs >3%p between 30 and 50 reps, go to 100 reps for that idea. Write stage3/summary_v1.csv (idea x scenario x policy metrics from 3-3 + Sim from 3-4), stage3/top10_v1.csv (rank,id,name,sim_mean: Sim averaged over the 9 scenarios, rule policy), stage3/convergence.md. Per-run parquet goes to stage3/runs/ (gitignored). Save stage3/config_snapshot/ (yaml copies + git commit hash). If runtime threatens the timeout, vectorize; do not drop scenarios.""")

# ---- 3+ (inserted after W28)
for k in range(6):
    w = 42 + k
    add(f"W{w}", f"Public data starting points for shortlist rank {k*5+1}-{k*5+5}", "C-6", ["stage1/shortlist.csv", "sim/ideas/"] + KR,
        ["data/public/{id}.json"], "every value has a source URL",
        [{"type": "per_idea", "source": "stage1/shortlist.csv", "ranks": [k*5+1, k*5+5], "files": [{"pattern": "data/public/{id}.json", "json_has": "sources"}]}],
        ["W19"], ASTRA, 50, True, stage="3+", instructions=f"""For ranks {k*5+1}..{k*5+5} of stage1/shortlist.csv gather public starting points via web search: relative search demand and seasonality (Naver DataLab pages if readable; no API keys are available, so do not call authenticated APIs), competitor app review counts/complaint types (App Store / Google Play), domestic competitor price tables, segment size (KOSIS / 통계청 / 소상공인 상권정보 pages). Write data/public/<id>.json: {{"id", "values": [{{"name","value","unit","source_url","date","is_estimate"}}], "sources": [...], "unavailable": [what needs an account, e.g. Naver 검색광고 keyword tool]}}. Do not edit sim/ideas cards here.""")

add("W48", "Engine extensions: 3 shocks, 3 baseline policies, hidden demand, pivots, autopsy", "B-1, B-2, B-3, C-4, C-5", ["sim/", "sim/ideas/", "data/public/"],
    ["sim/ (extended)", "sim/tests/", "stage3/policy_check.md"], "oracle >= playbook >= simple rule mostly holds",
    [{"type": "pytest", "paths": ["sim/tests"]}, {"type": "exists", "paths": ["stage3/policy_check.md"]}],
    ["W28"], SOL, 90, False, stage="3+", instructions="""Extend sim/: shocks (recession: conversion -30%, CAC +40%; platform free-feature entry; main channel cost x2 or blocked) applied to all ideas at the same time; baseline policies simple-rule / expert-playbook / oracle (knows true demand); hidden true demand (team sees only observed funnel; unserved demand recorded as missed and removed); pivot action (quarterly, costs 4-8 dev weeks + some churn; option value = survival(pivot allowed) - survival(forbidden)); failure autopsy classifier (plan C-4 categories) from the event log. Optionally fold data/public/<id>.json values into card defaults only where a card value is 추정 (record which). Add tests. Run a quick check across the 30 cards and write stage3/policy_check.md (Korean) showing oracle >= playbook >= simple mostly holds, with exceptions explained. Keep the round-1 CLI working.""")

for g in (1, 2, 3):
    add(f"W{48+g}", f"Evolution tournament generation {g}", "C-1", ["sim/", "sim/ideas/", "stage3/summary_v1.csv"] + ([f"runs/tournament/gen{g-1}/"] if g > 1 else []),
        [f"runs/tournament/gen{g}/"], "new cards pass T1-T4",
        [{"type": "glob_count", "pattern": f"runs/tournament/gen{g}/cards/*.yaml", "min": 16}, {"type": "exists", "paths": [f"runs/tournament/gen{g}/summary.csv", f"runs/tournament/gen{g}/lineage.json"]}],
        [f"W{47+g}"] if g > 1 else ["W48"], ASTRA, 60, False, stage="3+", instructions=f"""Generation {g} of the tournament (plan C-1): genes = target customer, pricing model/price, main channel, core feature bundle, Korean-adaptation style. Parents = top 8 {'from stage3/summary_v1.csv' if g == 1 else f'from runs/tournament/gen{g-1}/summary.csv'}. Create 8 crossovers + 8 mutations as cards in runs/tournament/gen{g}/cards/<newid>.yaml (one Korean line each, validated with sim.validate_card, each re-checked against T1-T4 from plan 1-3; failing ones replaced). Run fast mode 30 reps each (base scenario 1억/A). Write summary.csv (id, parents, sim score, t_pass) and lineage.json. Tournament code goes in sim/tournament.py (reuse across generations).""")

for b in (1, 2):
    add(f"W{51+b}", f"Red-team attacks on top-10 ideas, batch {b}", "C-3", ["stage3/top10_v1.csv", "sim/", "sim/ideas/"],
        [f"runs/redteam/attacks_b{b}.csv", f"runs/redteam/summary_b{b}.csv"], "3 attacks per idea",
        [{"type": "csv_rows", "path": f"runs/redteam/attacks_b{b}.csv", "min": 15}, {"type": "exists", "paths": [f"runs/redteam/summary_b{b}.csv"]}],
        ["W48"], ASTRA, 50, False, stage="3+", instructions=f"""For ranks {b*5-4}..{b*5} of stage3/top10_v1.csv: play a skeptical investor, the #1 domestic competitor and a big platform; produce 3 kill attacks per idea (Korean). Convert each to shock params (probability, month, magnitude) in runs/redteam/attacks_b{b}.csv (id, attacker, attack_ko, prob, month, effect params). Re-run fast mode (30 reps, base scenario) with each attack; write runs/redteam/summary_b{b}.csv with survival before/after and resilience score (smaller drop = higher).""")

add("W54", "Deep (weekly) mode engine with role agents, team notes, outputs, Korean ops calendar, llm.call cache", "D, F", ["sim/", "plan/execution_plan.md"],
    ["sim/deep/"], "cached re-run makes 0 LLM calls",
    [{"type": "glob_count", "pattern": "sim/deep/*.py", "min": 2}, {"type": "pytest", "paths": ["sim/tests"]}],
    ["W48"], SOL, 90, False, stage="3+", instructions="""Implement sim/deep/ per plan D and F: weekly loop (Mon plan -> week execution -> Fri metrics), 4 role agents with time budgets (default team from 2-5; NO team answers), team note <= 2,000 chars carried week to week, real artifacts (landing copy, price table, ad copy, sales email/Kakao message, CS reply) scored by a synthetic panel into a 0.7-1.3 conversion multiplier, Korean ops calendar (VAT Jan/Apr/Jul/Oct, 원천세·4대보험 10th monthly, 법인세 March, 설/추석 gaps), monthly board report.
LLM: sim/deep/llm.py `call(role, prompt) -> str` with an on-disk cache keyed by sha256 of the input (sim/deep/cache/). On cache miss it may invoke the LOCAL Codex CLI only: `C:\\Users\\nicho\\AppData\\Local\\Programs\\OpenAI\\Codex\\bin\\codex.exe exec -s read-only --ephemeral -m gpt-6.2-sol -` (prompt on stdin, 5 min timeout), counting against llm_budget (default 46 per run, 700 total in sim/deep/budget.json). On error/timeout/budget exhaustion fall back to the rule playbook decision and log it. No HTTP APIs, no API keys. Provide `python -m sim.deep.run --idea <id> --seed <n> --out runs/deep/<id>_s<n>` that is resumable month by month. Tests (with a fake LLM backend): cached re-run makes 0 calls; resume works.""")

for k in range(10):
    rank, seed = k // 2 + 1, k % 2 + 1
    w = 55 + k
    add(f"W{w}", f"Deep run: top-5 rank {rank}, seed {seed}", "D", ["stage3/top10_v1.csv", "sim/deep/"],
        ["runs/deep/{id}_s" + str(seed) + "/"], "18 board logs",
        [{"type": "per_idea", "source": "stage3/top10_v1.csv", "ranks": [rank, rank],
          "files": [{"pattern": "runs/deep/{id}_s" + str(seed) + "/board/*.md", "min_count": 18}]}],
        ["W54"], SOL, 90, False, stage="3+", instructions=f"""Take rank {rank} from stage3/top10_v1.csv. Run `.venv\\Scripts\\python.exe -m sim.deep.run --idea <id> --seed {seed} --out runs/deep/<id>_s{seed}` to completion (18 months, resumable). If it crashes, fix the bug minimally in sim/deep/ (keep tests green) and resume; do not restart finished months. Board reports go to runs/deep/<id>_s{seed}/board/month_XX.md (18 files).""")

add("W65", "Acquirer evaluation + cross-check queue", "C-2, B-5", ["stage3/summary_v1.csv", "stage3/top10_v1.csv", "runs/deep/"],
    ["runs/acquirers.csv", "runs/acquirer_profiles.md", "runs/crosscheck_queue.jsonl"], "20% sample queued for cross-check",
    [{"type": "csv_rows", "path": "runs/acquirers.csv", "min": 10}, {"type": "exists", "paths": ["runs/acquirer_profiles.md", "runs/crosscheck_queue.jsonl"]}],
    ["W48"], ASTRA, 50, True, stage="3+", instructions="""Build 7-10 acquirer profiles (네이버, 카카오, 토스, 쿠팡, 우아한형제들, 당근, 야놀자, sector #1s) with strategic interests and recent acquisitions (web search, cite URLs) in runs/acquirer_profiles.md. For each top-10 idea use its 18-month state (deep run if present, else fast-mode median) and score interest 0-5, reason, price range (revenue multiple + basis) per acquirer -> runs/acquirers.csv. Cross-validation by Grok cannot run tonight: write a random 20% sample (seed 20261209) of the LLM judgments (cards, acquirer, red-team, panel) to runs/crosscheck_queue.jsonl for a morning cross-check, and say so.""")

add("W66", "Bootstrap confidence intervals + pre-team scores", "B-6, E, 3-4", ["stage3/summary_v1.csv", "stage3/runs/", "runs/redteam/", "runs/acquirers.csv", "runs/tournament/"],
    ["analysis/bootstrap.py", "stage4/final_ranking_v0.csv"], "ties marked",
    [{"type": "csv_rows", "path": "stage4/final_ranking_v0.csv", "min": 10, "nonempty": ["id"]}, {"type": "exists", "paths": ["analysis/bootstrap.py"]}],
    ["W28"], SOL, 50, False, stage="3+", instructions="""Write analysis/bootstrap.py (reusable by W40): 95% bootstrap CIs for every metric and score from run logs; mark overlapping CIs as 동률. Compute Sim with the plan E additions (resilience 0.10, option value 0.05, acquisition appeal 0.10, others scaled down proportionally) where inputs exist; missing inputs -> neutral 0.5 and noted. Write stage4/final_ranking_v0.csv (pre-team; NO team info). NOTE: the plan lists stage4/final_ranking.csv as W66's output; W40 owns that file, so W66 writes the _v0 version.""")

# ---- back to stage 3
for k in range(10):
    w = 29 + k
    add(f"W{w}", f"LLM customer panel check for round-1 top-10 rank {k+1}", "2-1 (panel), 2-3", ["stage3/top10_v1.csv", "sim/ideas/", "sim/personas/", "stage3/summary_v1.csv"],
        ["stage3/panel/{id}.json"], "10 personas x month 3 and month 9",
        [{"type": "per_idea", "source": "stage3/top10_v1.csv", "ranks": [k+1, k+1], "files": [{"pattern": "stage3/panel/{id}.json", "json_has": "responses"}]}],
        ["W28"], ASTRA, 40, False, stage=3, instructions=f"""Idea = rank {k+1} of stage3/top10_v1.csv. Pick 10 personas from sim/personas/<id>.jsonl (stratified). You play each persona at month 3 and month 9 of a median run (product state from the engine), answering freely in Korean, then score the answers by fixed rules into trial/conversion/churn probabilities. Write stage3/panel/<id>.json: {{"id", "responses": [20 entries: persona_id, month, answer_ko, trial_p, convert_p, churn_reason], "panel_conversion", "model_conversion", "ratio", "adjustment": if ratio >= 2 or <= 0.5, move parameters by half the gap (state which)}}. Do not edit the idea card; W39 applies adjustments.""")

add("W39", "Calibrated re-run + sensitivity (CP3)", "2-3 (calibration), 3-5, 3-6", ["stage3/panel/", "stage3/summary_v1.csv", "sim/", "sim/ideas/"],
    ["stage3/summary.csv", "stage3/report.md", "stage3/config_snapshot/"], "summary + report written",
    [{"type": "csv_rows", "path": "stage3/summary.csv", "min": 200}, {"type": "exists", "paths": ["stage3/report.md"], "min_bytes": 3000},
     {"type": "glob_count", "pattern": "stage3/config_snapshot/*", "min": 1}],
    ["W28"] + [f"W{w}" for w in range(29, 39)], SOL, 90, False, stage=3, cp="CP3", instructions="""Apply panel adjustments (write calibrated copies to sim/ideas_calibrated/<id>.yaml; never overwrite W21-W26 cards), include shocks and baseline policies from W48 if available, re-run all 30 x 9 scenarios, sensitivity for the top 5 (conversion calibration factor, price, CAC, churn, MVP months each +/-30%; any single-variable rank flip -> add to 'assumptions to verify by interview'). If no benchmark for calibration factor, run 0.3/0.5/0.7. Write stage3/summary.csv, stage3/report.md (Korean: MRR distribution chart images or tables, survival bars, sensitivity table, failure-cause summary, and the assumptions that moved results most), stage3/config_snapshot/ (yaml + git hash). If results clash with intuition, find and explain the driving variable.""")

add("W40", "Team inputs, Sim_team, Fit, Final, top-3 comparison (CP4)", "4-0 to 4-5", ["ops/team_answers.yaml", "stage3/summary.csv", "stage4/final_ranking_v0.csv", "analysis/bootstrap.py", "runs/acquirers.csv", "sim/"],
    ["stage4/team_profile.yaml", "stage4/final_ranking.csv", "stage4/interview_guide.md", "final_report.md"], "top-3 comparison written",
    [{"type": "exists", "paths": ["stage4/team_profile.yaml", "stage4/interview_guide.md", "final_report.md"]},
     {"type": "csv_rows", "path": "stage4/final_ranking.csv", "min": 10, "nonempty": ["id", "Final"]}],
    ["W39", "W66"], ASTRA, 90, False, stage=4, cp="CP4", instructions="""This is the ONLY item allowed to read ops/team_answers.yaml. Read it (if missing, use plan 4-0 and defaults). Write stage4/team_profile.yaml: each grill-me question (4-2), the answer or default, the mapped parameter, and '미확인' where unanswered. Never record careers, domain experience or skills anywhere (time facts only).
Team scenario: build it from team_answers (headcount/hours -> monthly team hours; capital; runway months with unpaid salary; funding preference). PRIMARY scenario = revenue-led: no grant and no investment inflows. SECONDARY scenario = plan-default grant/TIPS probabilities and delays. Re-run stage 3 with the team parameters for both (sim CLI), rank on PRIMARY, report both. Compute Sim_team (4-0 weights), Fit (4-3; F_constraint keeps the TIPS/grant-fit third as the plan defines; F_motivation from answers or default 3 marked 미확인), Final (4-4), bootstrap CIs via analysis/bootstrap.py, tie rule (<5 points -> clear domestic acquirer first), selection rules 4-4.
Outputs: stage4/final_ranking.csv (id, Sim, Sim_team, Fit parts, Final, CI, tie flag, primary and secondary columns), stage4/interview_guide.md (per top-3: questions + how to find interviewees, online only), final_report.md (Korean; plan 4-5 contents; 90-day plan drafts x3; state at top that Nick prefers revenue-led growth over depending on grants/investment, which are welcome as upside; list every 미확인 default used).""")

add("W67", "Real-market validation prep: 3 landing pages + ad copy (files only)", "B-7", ["stage4/final_ranking.csv", "final_report.md", "sim/ideas/"],
    ["validation/"], "files exist (team approval needed before anything goes live)",
    [{"type": "glob_count", "pattern": "validation/*.html", "min": 3}, {"type": "exists", "paths": ["validation/ad_copy.md", "validation/README.md"]}],
    ["W40"], ASTRA, 40, False, stage=4, instructions="""Create validation/<id>.html for the top 3 (single self-contained static file each, Korean, pre-registration form that posts nowhere - use a placeholder action and a visible note '배포 전 팀 승인 필요'), validation/ad_copy.md (Naver/Meta/Kakao ad copy variants, budget suggestion for 1-2 weeks, metrics to measure), validation/README.md (how to measure CTR / pre-registration rate and feed back into cards). NEVER deploy, publish, upload, buy ads, or start any server for public access.""")

add("W68", "Result report: report/index.html (python -m report.build)", "결과 리포트 섹션 (also called W41 in the plan text)", ["stage1/", "stage3/", "stage4/", "runs/", "final_report.md"],
    ["report/build.py", "report/index.html"], "all charts render, no NaN, single file",
    [{"type": "exists", "paths": ["report/build.py", "report/index.html"], "min_bytes": 50000},
     {"type": "pattern_count", "path": "report/index.html", "pattern": "plotly-graph-div", "min": 10},
     {"type": "pattern_absent", "path": "report/index.html", "pattern": "\\bNaN\\b"}],
    ["W40"], SOL, 90, False, stage=4, instructions="""Implement report/ (~600 lines) and run `.venv\\Scripts\\python.exe -m report.build` to produce report/index.html: single file, all CSS/JS/plotly inlined (include_plotlyjs='inline' once), opens offline and on mobile. Sections and rules exactly per the plan's report section (10 sections + appendix + advanced sections where data exists; conclusion-sentence chart titles; 만 원/억 원; fixed 3 colors; red only for cash risk; story sentences from event logs for P10/median/P90 runs; honesty line at top and appendix). Missing upstream data -> show a clear '데이터 없음 (작업 Wxx 실패)' note instead of NaN. Verify: >=10 plotly charts, no 'NaN' text. Do not start a web server (never port 8710); if you check rendering, open the file directly.""")

state = {"run": "overnight-20261209", "branch": "overnight/run-20261209",
         "notes": ["Order follows plan '작업 목록': W01-W28, then 3+ items W42-W66 (plan: inserted after W28), then W29-W40, W67, W68.",
                   "Plan text names the report build 'W41' in the report section and 'W68' in the 3+ table; they are the same work, run once as W68.",
                   "W66 writes stage4/final_ranking_v0.csv (pre-team) so that W40 alone owns stage4/final_ranking.csv.",
                   "Checkpoints CP1-CP4 do not stop this run (Nick, 2026-12-09); the runner only logs them.",
                   "Grok cross-validation (B-5) cannot run unattended; W65 queues a 20% sample in runs/crosscheck_queue.jsonl."],
         "items": items}
out = sys.argv[1] if len(sys.argv) > 1 else "plan/state.json"
with open(out, "w", encoding="utf-8") as f:
    json.dump(state, f, ensure_ascii=False, indent=2)
print(len(items), "items ->", out)
