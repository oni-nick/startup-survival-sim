# ops: overnight runner

- `launch.ps1` starts `runner.ps1` detached (idempotent: does nothing if `ops/runner.pid` is a live runner). Relaunch = run it again.
- `runner.ps1` loops over `plan/state.json`: next todo item whose deps are finished -> `codex exec` -> done-check (`ops/state.py check`) -> commit + push on `overnight/run-20261209`. 2 attempts per item, then `failed`, and the run continues. A failed/skipped dependency only skips an item when it left no output at all.
- `state.py` is the only code that edits `plan/state.json` (atomic writes; restart resumes; `doing` items are retried).
- `watch.ps1` read-only status. Logs: `ops/logs/runner.log` (KST, ends with `=== FINISHED: ... ===`), `ops/logs/<id>-<n>.log(.err)`, `<id>-<n>.last.md`.
- Dry run: `python ops/gen_dry_state.py; powershell -File ops/runner.ps1 -DryRun -StateFile ops/dry/state.json` (no codex, no git; log `ops/logs/dryrun.log`).
- `team_answers.yaml`: Nick's stage-4 answers (time/money facts only). Only W40 reads it.
- Main is never touched by the runner; merging is Nick's call.
