"""Builds ops/dry/state.json for `runner.ps1 -DryRun` (no codex, no git)."""
import json, os
def it(id, deps, create, outputs, need, cp=None):
    return dict(id=id, title=f"dry {id}", section="-", stage=0, inputs=[], outputs=outputs, done_check="file exists",
                checks=[{"type": "exists", "paths": need}], depends_on=deps, model="none", timeout_min=1, web_search=False,
                checkpoint=cp, instructions="dry", dry_create=create, status="todo", attempts=0, last_error=None,
                started_at=None, finished_at=None)
items = [it("D1", [], ["ops/dry/out/d1.txt"], ["ops/dry/out/d1.txt"], ["ops/dry/out/d1.txt"], cp="CP1"),
         it("D2", [], [], ["ops/dry/out/d2.txt"], ["ops/dry/out/d2.txt"]),
         it("D3", ["D2"], ["ops/dry/out/d3.txt"], ["ops/dry/out/d3.txt"], ["ops/dry/out/d3.txt"]),
         it("D2b", [], ["ops/dry/out/d2b_partial.txt"], ["ops/dry/out/d2b*"], ["ops/dry/out/d2b_final.txt"]),
         it("D4", ["D1", "D2b"], ["ops/dry/out/d4.txt"], ["ops/dry/out/d4.txt"], ["ops/dry/out/d4.txt"])]
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(root, "ops", "dry"), exist_ok=True)
json.dump({"items": items}, open(os.path.join(root, "ops", "dry", "state.json"), "w", encoding="utf-8"), indent=2)
print("dry state written")
