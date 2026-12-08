"""State helper for ops/runner.ps1. The runner is the only writer of plan/state.json.
Usage: python ops/state.py [--state PATH] <cmd> ...
  reset-doing | next | get <id> <field> | set <id> <status> [--attempts N] [--error MSG]
  prompt <id> <outfile> | check <id> | summary | dryexec <id>
"""
import argparse, glob, json, os, re, subprocess, sys, datetime, csv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TERMINAL = {"done", "failed", "skipped"}
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
if not os.path.exists(PY):
    PY = sys.executable

def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " KST"

def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def save(path, s):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

def item(s, id):
    for it in s["items"]:
        if it["id"] == id:
            return it
    sys.exit(f"no item {id}")

def p(rel):
    return os.path.join(ROOT, rel.replace("/", os.sep))

def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def ids_for(source, lo, hi):
    rows = read_csv(p(source))
    out = []
    for r in rows:
        try:
            rk = int(float(r.get("rank", "")))
        except ValueError:
            continue
        if lo <= rk <= hi:
            out.append(str(r["id"]).strip())
    if len(out) != hi - lo + 1:
        raise RuntimeError(f"{source}: expected ranks {lo}-{hi}, found {len(out)}")
    return out

def run_check(c):
    t = c["type"]
    if t == "exists":
        for rel in c["paths"]:
            f = p(rel)
            if not os.path.exists(f):
                return f"missing {rel}"
            if c.get("min_bytes") and os.path.isfile(f) and os.path.getsize(f) < c["min_bytes"]:
                return f"{rel} smaller than {c['min_bytes']} bytes"
    elif t == "csv_rows":
        f = p(c["path"])
        if not os.path.exists(f):
            return f"missing {c['path']}"
        rows = read_csv(f)
        n = len(rows)
        if "exact" in c and n != c["exact"]:
            return f"{c['path']} has {n} rows, expected {c['exact']}"
        if "min" in c and n < c["min"]:
            return f"{c['path']} has {n} rows, expected >= {c['min']}"
        for col in c.get("nonempty", []):
            if rows and col not in rows[0]:
                return f"{c['path']} lacks column {col}"
            bad = [i for i, r in enumerate(rows) if not str(r.get(col) or "").strip()]
            if bad:
                return f"{c['path']} empty {col} in {len(bad)} rows"
        if "ids_range" in c:
            lo, hi = c["ids_range"]
            got = sorted(int(float(r["id"])) for r in rows)
            if got != list(range(lo, hi + 1)):
                return f"{c['path']} ids are not exactly {lo}..{hi}"
    elif t == "glob_count":
        n = len(glob.glob(p(c["pattern"])))
        if n < c["min"]:
            return f"{c['pattern']}: {n} files < {c['min']}"
    elif t == "pattern_count":
        f = p(c["path"])
        if not os.path.exists(f):
            return f"missing {c['path']}"
        n = len(re.findall(c["pattern"], open(f, encoding="utf-8", errors="replace").read()))
        if n < c["min"]:
            return f"{c['path']}: '{c['pattern']}' found {n} < {c['min']}"
    elif t == "pattern_absent":
        f = p(c["path"])
        if os.path.exists(f) and re.search(c["pattern"], open(f, encoding="utf-8", errors="replace").read()):
            return f"{c['path']} contains '{c['pattern']}'"
    elif t == "pytest":
        paths = [x for x in c["paths"] if os.path.exists(p(x))]
        if not paths:
            return "no test paths"
        r = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", *paths], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
        if r.returncode != 0:
            tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
            return "pytest failed: " + " / ".join(tail)
    elif t == "per_idea":
        try:
            ids = ids_for(c["source"], *c["ranks"])
        except Exception as e:
            return str(e)
        for id in ids:
            for spec in c["files"]:
                pat = spec["pattern"].replace("{id}", id)
                hits = glob.glob(p(pat))
                if len(hits) < spec.get("min_count", 1):
                    return f"{pat}: {len(hits)} files < {spec.get('min_count', 1)}"
                if "min_lines" in spec:
                    n = sum(1 for ln in open(hits[0], encoding="utf-8", errors="replace") if ln.strip())
                    if n < spec["min_lines"]:
                        return f"{pat}: {n} lines < {spec['min_lines']}"
                if "json_has" in spec:
                    try:
                        d = json.load(open(hits[0], encoding="utf-8"))
                    except Exception as e:
                        return f"{pat}: bad json {e}"
                    if not d.get(spec["json_has"]):
                        return f"{pat}: empty '{spec['json_has']}'"
            if "validate_cmd" in c and os.path.exists(p("sim/validate_card.py")):
                cmd = [PY] + [a.replace("{id}", id) for a in c["validate_cmd"]]
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
                if r.returncode != 0:
                    return f"validate_card {id} failed: " + (r.stdout + r.stderr).strip()[-200:]
    else:
        return f"unknown check type {t}"
    return None

def outputs_present(it):
    """True if any output of item `it` exists on disk (partial output counts)."""
    for rel in it["outputs"]:
        pat = rel.split(" ")[0].replace("{id}", "*").rstrip("/")
        hits = glob.glob(p(pat))
        if any(os.path.isfile(h) or (os.path.isdir(h) and os.listdir(h)) for h in hits):
            return True
    return False

def missing_dep_outputs(s, bad):
    """Failed/skipped dependencies that left no output at all."""
    by = {x["id"]: x for x in s["items"]}
    return [d for d in bad if not outputs_present(by[d])]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default=p("plan/state.json"))
    ap.add_argument("cmd")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--attempts", type=int)
    ap.add_argument("--error")
    a = ap.parse_args()
    s = load(a.state)
    if a.cmd == "reset-doing":
        n = 0
        for it in s["items"]:
            if it["status"] == "doing":
                it["status"] = "todo"; n += 1
        save(a.state, s); print(n)
    elif a.cmd == "next":
        st = {it["id"]: it["status"] for it in s["items"]}
        for it in s["items"]:
            if it["status"] != "todo":
                continue
            deps = it["depends_on"]
            if any(st.get(d) not in TERMINAL for d in deps):
                continue
            bad = [d for d in deps if st.get(d) != "done"]
            if bad:
                miss = missing_dep_outputs(s, bad)
                if miss:
                    print(f"{it['id']}\tskip\tdependency {','.join(bad)} not done; no output at all from {', '.join(miss)}")
                    return
                print(f"{it['id']}\trun\tdependency {','.join(bad)} not done but inputs exist")
                return
            print(f"{it['id']}\trun\tok")
            return
        print("NONE")
    elif a.cmd == "get":
        v = item(s, a.args[0])[a.args[1]]
        print(json.dumps(v) if isinstance(v, (list, dict, bool)) or v is None else v)
    elif a.cmd == "set":
        it = item(s, a.args[0]); it["status"] = a.args[1]
        if a.attempts is not None: it["attempts"] = a.attempts
        if a.error is not None: it["last_error"] = a.error[:1500]
        if a.args[1] == "doing": it["started_at"] = now()
        if a.args[1] in TERMINAL: it["finished_at"] = now()
        save(a.state, s)
    elif a.cmd == "prompt":
        it = item(s, a.args[0])
        pre = open(p("plan/prompt_preamble.md"), encoding="utf-8").read()
        spec = {k: it[k] for k in ("id", "title", "section", "stage", "inputs", "outputs", "done_check", "depends_on", "checkpoint")}
        spec["runner_checks"] = it["checks"]
        dep_note = ""
        st = {x["id"]: x["status"] for x in s["items"]}
        bad = [d for d in it["depends_on"] if st.get(d) != "done"]
        if bad:
            dep_note = f"\nWARNING: dependencies {', '.join(bad)} did not finish successfully. Work with whatever inputs exist, note gaps in your outputs, and still meet the done condition.\n"
        if it["attempts"] > 1 and it.get("last_error"):
            dep_note += f"\nThis is retry attempt {it['attempts']}. Previous attempt failed the runner check with: {it['last_error']}\nContinue from what already exists; fix the cause.\n"
        body = (pre + "\n\n---\n\n# Your work item\n\n```json\n" + json.dumps(spec, ensure_ascii=False, indent=2) +
                "\n```\n\n## Item instructions\n\n" + it["instructions"] + "\n" + dep_note +
                "\nWhen finished, make sure every runner check above would pass, then reply with a 3-line summary.\n")
        with open(a.args[1], "w", encoding="utf-8", newline="\n") as f:  # UTF-8 without BOM
            f.write(body)
    elif a.cmd == "check":
        it = item(s, a.args[0])
        for c in it["checks"]:
            err = run_check(c)
            if err:
                print(err); sys.exit(1)
        print("pass")
    elif a.cmd == "summary":
        from collections import Counter
        c = Counter(it["status"] for it in s["items"])
        print(f"done={c.get('done',0)} failed={c.get('failed',0)} skipped={c.get('skipped',0)} todo={c.get('todo',0)} doing={c.get('doing',0)}")
    elif a.cmd == "dryexec":
        it = item(s, a.args[0])
        for rel in it.get("dry_create", []):
            os.makedirs(os.path.dirname(p(rel)), exist_ok=True)
            open(p(rel), "w", encoding="utf-8").write("dry\n")
        print("dryexec created", it.get("dry_create", []))
    else:
        sys.exit("unknown cmd")

if __name__ == "__main__":
    main()
