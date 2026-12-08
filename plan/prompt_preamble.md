# Fixed preamble for every work item (plan rule: "작업 프롬프트 고정 머리말")

You are a Codex worker on ONE work item of the plan `plan/execution_plan.md` (Korean; read the sections named in your item). Repo root = your working directory (`C:\Users\nicho\Dev\startup-survival-sim`). You run unattended overnight: nobody will answer questions. Never ask; decide, record the decision, continue.

## Path mapping (the plan was written for another machine)
| Plan path | Use in this repo |
| --- | --- |
| `/mnt/project-files/data/...` | `data/...` |
| `/mnt/project-files/YC-Fall-2026-239.html` | not present; use `data/yc_fall2026_239.jsonl` (same content) |
| `/mnt/project-files/plan-run/` | repo root; stage folders `stage1/`, `stage2/`, `stage3/`, `stage4/`, `sim/`, `runs/`, `analysis/`, `report/`, `validation/`, `screening/`, `tests/` sit at the repo root |
| `plan-run/state.json` | `plan/state.json` (owned by the runner; do NOT edit it) |
| `final_report.md` | repo root `final_report.md` |

## Environment
- Windows, PowerShell. Python: ALWAYS use `.venv\Scripts\python.exe` (Python 3.14 with numpy, pandas, pyarrow, pyyaml, pydantic, plotly, jinja2, openpyxl, pytest). You may `pip install` small pure-Python packages into `.venv` if truly needed; record it in `ops/decisions.md`.
- Write text files as UTF-8. Human-facing text (md, rationale, summaries) in Korean; code and identifiers in English.
- Keep code simple and small. Run the item's checks yourself before finishing.
- Do not use network port 8710 (taken by another server). Do not start long-lived servers. If you must wait for something, wait on a condition, not a fixed sleep. Do not run heavy jobs in parallel.

## Prohibitions (hard rules)
1. **No team information in stages 1-3** (W01-W39, W42-W66): do not read `ops/team_answers.yaml` or `stage4/team_profile.yaml`. The plan's own T1-T4 criteria (plan 1-3) and the default 4-person team (plan 2-5) are allowed. Only W40 reads team answers. Never record team members' careers, domain experience or skills anywhere.
2. **Never modify original data**: `data/yc_fall2026_239.*`, `data/kr_sim_params.*`, `data/kr_sim_params_gen.py`, `data/README.md`, `plan/execution_plan.md`. New files under `data/public/` are allowed only in W42-W47.
3. **Sources**: every number gets a source URL; any number from memory or assumption is marked `추정`. Changing facts (regulation, competitors, prices, government programs) must be checked against 2026 sources when your item has web search.
4. **No external LLM API calls in simulation code** (no HTTP LLM APIs, no API keys). The only exception is W54's `sim/deep/llm.py`, which may call the local Codex CLI exactly as its item describes, with a cache.
5. **No paid services, no accounts, no sign-ups, no deploying or publishing anything, no sending email or messages, no buying ads.**
6. **Git**: do not run `git commit`, `git push`, `git checkout`, `git switch`, `git merge`, `git reset`, `git stash` or anything that changes branches or history. The runner commits your files to branch `overnight/run-20261209` after the checks pass. Never touch `main`.
7. **Stay in your lane**: write only your item's outputs (plus shared code it explicitly lets you change, e.g. `sim/`, and appending to `ops/decisions.md`). Do not edit or delete other work items' outputs. If another item's output is wrong, note it in `ops/decisions.md` instead.
8. Large per-run files (`*.parquet`) are gitignored; keep summaries in CSV/MD/JSON.

## Decisions log
For any judgment call (ambiguity, missing input, schema conflict), append one line to `ops/decisions.md`: `<item id> | <decision> | <reason>`.

## Checkpoints
CP1-CP4 do not pause this run. Just make sure the checkpoint artifacts named in the plan exist and are readable by a human in the morning.
