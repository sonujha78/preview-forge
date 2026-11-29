import json, subprocess, sys, time, urllib.request
from datetime import datetime, timedelta
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from forge import cli, core

TRUTH = ROOT / "scenarios" / "drills_ground_truth.yaml"
OUT = ROOT / "results" / "drills.json"
REPORT = ROOT / "reports" / "drills.md"


def forge(*args):
    r = subprocess.run([sys.executable, "-m", "forge", *map(str, args)], cwd=ROOT,
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def http(pr, path, method="GET", body=None):
    req = urllib.request.Request("http://localhost:22000" + path, method=method,
                                 headers={"Host": f"pr-{pr}.localhost", "Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body else None)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()
    except Exception:
        return None, ""


def version(pr):
    s, b = http(pr, "/version")
    return json.loads(b)["version"] if s == 200 else None


def ntasks(pr):
    s, b = http(pr, "/tasks")
    return len(json.loads(b)) if s == 200 else None


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True).stdout.strip()


def leftovers(pr):
    n = f"name=pfg-pr-{pr}-"
    return docker("ps", "-aq", "--filter", n) + docker("volume", "ls", "-q", "--filter", n) \
        + docker("network", "ls", "-q", "--filter", n)


def restarts(name):
    return int(docker("inspect", name, "--format", "{{.RestartCount}}") or 0)


def wait_for(cond, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(2)
    return False


def d_migration_fails():
    bad = ROOT / "app" / "migrations" / "003_bad.sql"
    forge("up", 201, "main", "--sha", "v1")
    try:
        bad.write_text("THIS IS NOT VALID SQL;\n")
        code, _ = forge("update", 201, "main", "--sha", "v2")
    finally:
        bad.unlink(missing_ok=True)
    c = {"update_exit_nonzero": code != 0,
         "status_failed": cli.load().get("pfg-pr-201", {}).get("status") == "failed",
         "old_version_still_served": version(201) == "v1"}
    code, _ = forge("up", 201, "main", "--sha", "v3")
    c["recovers_after_fix"] = code == 0 and version(201) == "v3" \
        and cli.load()["pfg-pr-201"]["status"] == "running"
    forge("down", 201)
    return c


def d_app_crash():
    forge("up", 202, "main", "--sha", "v1")
    before = restarts("pfg-pr-202-app")
    docker("exec", "pfg-pr-202-app", "python", "-c", "import os, signal; os.kill(1, signal.SIGTERM)")
    wait_for(lambda: restarts("pfg-pr-202-app") > before and http(202, "/healthz")[0] == 200, 90)
    c = {"restart_count_increased": restarts("pfg-pr-202-app") > before,
         "healthy_again": http(202, "/healthz")[0] == 200}
    forge("down", 202)
    return c


def d_parallel_up():
    ps = [subprocess.Popen([sys.executable, "-m", "forge", "up", str(p), "main", "--sha", "v1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
          for p in (203, 204)]
    codes = [p.wait() for p in ps]
    http(203, "/tasks", "POST", {"title": "only in 203"})
    c = {"both_exit_zero": codes == [0, 0],
         "both_healthy": http(203, "/healthz")[0] == 200 and http(204, "/healthz")[0] == 200,
         "both_listed": {"pfg-pr-203", "pfg-pr-204"} <= set(cli.load()),
         "separate_data": ntasks(203) == 6 and ntasks(204) == 5}
    forge("down", 203)
    forge("down", 204)
    return c


def d_down_twice():
    forge("up", 205, "main", "--sha", "v1")
    forge("down", 205)
    code, _ = forge("down", 205)
    return {"second_exit_zero": code == 0, "all_resources_gone": leftovers(205) == ""}


def d_ttl_gc():
    forge("up", 206, "main", "--sha", "v1")
    forge("up", 207, "main", "--sha", "v1")
    st = cli.load()
    st["pfg-pr-206"]["last_activity"] = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
    cli.save(st)
    forge("gc", "--open-prs", "206,207", "--delete")
    c = {"expired_removed": leftovers(206) == "" and "pfg-pr-206" not in cli.load(),
         "fresh_kept": http(207, "/healthz")[0] == 200}
    forge("down", 207)
    return c


def d_foreign_name():
    docker("rm", "-f", "drill-decoy")
    docker("run", "-d", "--name", "drill-decoy", "alpine:3.20", "sleep", "600")
    forge("up", 208, "main", "--sha", "v1")
    try:
        cli.destroy("drill-decoy")
        refused = False
    except core.UnsafeTarget:
        refused = True
    forge("gc", "--open-prs", "", "--delete")
    running = docker("inspect", "drill-decoy", "--format", "{{.State.Running}}") == "true"
    c = {"destroy_refused": refused,
         "decoy_untouched_by_gc": running and leftovers(208) == ""}
    docker("rm", "-f", "drill-decoy")
    return c


def d_quota():
    saved = cli.load()
    now = datetime.now().isoformat(timespec="seconds")
    fake = {f"pfg-pr-90{i}": {"pr": 900 + i, "branch": "x", "sha": "x", "created": now,
                              "last_activity": now, "status": "running"} for i in range(1, 6)}
    cli.save({**saved, **fake})
    try:
        code, _ = forge("up", 906, "main", "--sha", "v1")
        c = {"sixth_refused": code != 0, "no_container_created": leftovers(906) == ""}
    finally:
        cli.save(saved)
    return c


DRILLS = {"migration_fails": d_migration_fails, "app_crash": d_app_crash, "parallel_up": d_parallel_up,
          "down_twice": d_down_twice, "ttl_gc": d_ttl_gc, "foreign_name_refused": d_foreign_name,
          "quota_refused": d_quota}


def run():
    if cli.load():
        print("environments already exist: run 'python -m forge down <pr>' first")
        return 3
    res = {}
    for name, fn in DRILLS.items():
        print("drill:", name, flush=True)
        res[name] = fn()
        print("  ", res[name], flush=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, indent=2, sort_keys=True) + "\n")
    report(res)
    return 0


def report(res):
    lines = ["# Failure drills", "", "| Drill | Check | Result |", "|---|---|---|"]
    for name in DRILLS:
        for chk, ok in sorted(res[name].items()):
            lines.append(f"| {name} | {chk} | {'pass' if ok else 'FAIL'} |")
    REPORT.write_text("\n".join(lines) + "\n")


def verify():
    truth = yaml.safe_load(TRUTH.read_text())["drills"]
    res = json.loads(OUT.read_text())
    bad = 0
    for name, exp in truth.items():
        got = res.get(name, {})
        ok = set(got) == set(exp["expect"]) and all(got.values())
        print("OK  " if ok else "FAIL", name, "" if ok else {k: v for k, v in got.items() if not v})
        bad += 0 if ok else 1
    return 1 if bad else 0


def replay():
    report(json.loads(OUT.read_text()))
    print("report regenerated from recorded drills")
    return 0


if __name__ == "__main__":
    sys.exit({"run": run, "verify": verify, "replay": replay}[sys.argv[1]]())
