import argparse, contextlib, fcntl, os, json, secrets, subprocess, sys, time, urllib.request
from datetime import datetime
from pathlib import Path
from forge import core

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "envs.json"
ENV_COMPOSE = ROOT / "config" / "env.compose.yml"
PROXY_COMPOSE = ROOT / "config" / "proxy.compose.yml"
PROXY_NET = "pfg-proxy-net"
MAX_ENVS = 5
TTL_HOURS = 24


def now():
    return datetime.now().isoformat(timespec="seconds")


def sh(cmd, env=None, check=True):
    return subprocess.run(cmd, env={**os.environ, **(env or {})}, check=check,
                          capture_output=True, text=True)


def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2))


@contextlib.contextmanager
def locked():
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE.parent / "lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def set_entry(name, entry):
    with locked():
        state = load()
        state[name] = entry
        save(state)


def remove_entry(name):
    with locked():
        state = load()
        state.pop(name, None)
        save(state)


def ensure_proxy():
    if sh(["docker", "network", "inspect", PROXY_NET], check=False).returncode != 0:
        sh(["docker", "network", "create", PROXY_NET])
    sh(["docker", "compose", "-f", str(PROXY_COMPOSE), "up", "-d"])


def existing_password(name):
    r = sh(["docker", "inspect", f"{name}-db", "--format",
            "{{range .Config.Env}}{{println .}}{{end}}"], check=False)
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        if line.startswith("POSTGRES_PASSWORD="):
            return line.split("=", 1)[1]
    return None


def compose(name, pr, args, pw="x", sha="x", image="x"):
    env = {"NAME": name, "PR": str(pr), "DB_PASSWORD": pw, "GIT_SHA": sha, "IMAGE": image}
    return sh(["docker", "compose", "-p", name, "-f", str(ENV_COMPOSE), *args], env=env, check=False)


def wait_healthy(pr, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        try:
            req = urllib.request.Request("http://localhost:22000/healthz",
                                         headers={"Host": f"pr-{pr}.localhost"})
            if urllib.request.urlopen(req, timeout=3).status == 200:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def up(pr, branch, sha):
    name = core.guard(core.env_name(pr))
    state = load()
    core.check_quota(set(state), name, MAX_ENVS)
    ensure_proxy()
    image = f"pfg-app:{name}"
    if sh(["docker", "build", "-q", "-t", image, "--build-arg", f"GIT_SHA={sha}",
           str(ROOT / "app")], check=False).returncode != 0:
        print(f"{name}: image build failed")
        return 1
    pw = existing_password(name) or secrets.token_hex(8)
    if name in state:
        # existing env: run migrations first, so a bad migration never touches the running app
        m = compose(name, pr, ["run", "--rm", "--no-deps", "init"], pw, sha, image)
        if m.returncode != 0:
            failed = dict(state[name])
            failed["status"] = "failed"
            set_entry(name, failed)
            print(f"{name}: migration failed, old version keeps running (run: python -m forge logs {pr})")
            return 1
    r = compose(name, pr, ["up", "-d"], pw, sha, image)
    entry = state.get(name, {"pr": pr, "created": now()})
    entry.update(branch=branch, sha=sha, last_activity=now())
    if r.returncode != 0 or not wait_healthy(pr):
        entry["status"] = "failed"
        set_entry(name, entry)
        print(f"{name}: FAILED (run: python -m forge logs {pr})")
        return 1
    entry["status"] = "running"
    set_entry(name, entry)
    print(f"{name}: running -> http://pr-{pr}.localhost:22000/")
    return 0


def update(pr, branch, sha):
    if core.env_name(pr) not in load():
        print(f"pfg-pr-{pr}: does not exist, use 'up' first")
        return 1
    return up(pr, branch, sha)


def destroy(name):
    core.guard(name)
    pr = int(name.rsplit("-", 1)[1])
    compose(name, pr, ["down", "-v", "--remove-orphans"])
    sh(["docker", "rmi", f"pfg-app:{name}"], check=False)
    remove_entry(name)


def health(name):
    r = sh(["docker", "inspect", f"{name}-app", "--format", "{{.State.Health.Status}}"], check=False)
    return r.stdout.strip() if r.returncode == 0 else "gone"


def age(iso):
    s = int((datetime.now() - datetime.fromisoformat(iso)).total_seconds())
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def list_envs():
    state = load()
    print(f"{'ENV':10} {'PR':>3} {'BRANCH':16} {'SHA':8} {'AGE':7} {'STATUS':8} HEALTH")
    for name, e in sorted(state.items()):
        print(f"{name:10} {e['pr']:>3} {e['branch']:16} {e['sha'][:7]:8} {age(e['created']):7} "
              f"{e['status']:8} {health(name)}")
    if not state:
        print("(no environments)")


def logs(pr):
    name = core.guard(core.env_name(pr))
    for part in ("init", "app"):
        r = sh(["docker", "logs", f"{name}-{part}", "--tail", "30"], check=False)
        print(f"--- {name}-{part} ---")
        print((r.stdout + r.stderr).strip())


def gc(open_prs, ttl_hours, delete, now_iso):
    state = load()
    if open_prs is None:
        open_prs = {e["pr"] for e in state.values()}
    envs = [{"name": n, "pr": e["pr"], "last_activity": e["last_activity"]} for n, e in state.items()]
    plan = core.gc_plan(envs, now_iso, ttl_hours, open_prs)
    for name, reason in plan:
        print(("deleting" if delete else "would delete"), name, "-", reason)
        if delete:
            destroy(name)
    if not plan:
        print("nothing to clean")
    elif not delete:
        print("dry-run: nothing was deleted (use --delete)")
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(prog="forge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("up", "update"):
        p = sub.add_parser(c)
        p.add_argument("pr", type=int)
        p.add_argument("branch")
        p.add_argument("--sha", default="local")
    sub.add_parser("down").add_argument("pr", type=int)
    sub.add_parser("list")
    sub.add_parser("logs").add_argument("pr", type=int)
    g = sub.add_parser("gc")
    g.add_argument("--open-prs")
    g.add_argument("--ttl-hours", type=int, default=TTL_HOURS)
    g.add_argument("--delete", action="store_true")
    g.add_argument("--now")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "up":
            return up(a.pr, a.branch, a.sha)
        if a.cmd == "update":
            return update(a.pr, a.branch, a.sha)
        if a.cmd == "down":
            destroy(core.env_name(a.pr))
            print(f"{core.env_name(a.pr)}: removed")
            return 0
        if a.cmd == "list":
            list_envs()
            return 0
        if a.cmd == "logs":
            logs(a.pr)
            return 0
        if a.cmd == "gc":
            prs = {int(x) for x in a.open_prs.split(",") if x} if a.open_prs is not None else None
            gc(prs, a.ttl_hours, a.delete, a.now or now())
            return 0
    except core.QuotaExceeded as e:
        print(f"refused: {e}")
        return 1
    except core.UnsafeTarget as e:
        print(f"refused: {e}")
        return 3
    except Exception as e:
        print(f"tool error: {type(e).__name__}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
