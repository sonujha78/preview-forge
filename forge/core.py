import re
from datetime import datetime, timedelta

PREFIX = "pfg-"
NAME_RE = re.compile(r"^pfg-[a-z0-9][a-z0-9-]*$")


class UnsafeTarget(Exception):
    pass


class QuotaExceeded(Exception):
    pass


def env_name(pr):
    if not isinstance(pr, int) or isinstance(pr, bool) or pr <= 0:
        raise ValueError("PR number must be a positive integer")
    return f"{PREFIX}pr-{pr}"


def guard(name):
    """Every destructive action must pass through here first."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise UnsafeTarget(f"refusing to touch '{name}': not a pfg- environment")
    return name


def is_expired(last_activity, now, ttl_hours):
    age = datetime.fromisoformat(now) - datetime.fromisoformat(last_activity)
    return age > timedelta(hours=ttl_hours)


def check_quota(existing_names, name, max_envs):
    if name in existing_names:
        return  # update of an existing environment is always allowed
    if len(existing_names) >= max_envs:
        raise QuotaExceeded(f"limit of {max_envs} environments reached")


def gc_plan(envs, now, ttl_hours, open_prs):
    """Return [(name, reason)] to delete. Foreign (non pfg-) items are never planned."""
    plan = []
    for e in envs:
        if not NAME_RE.match(e["name"]):
            continue
        if e["pr"] not in open_prs:
            plan.append((e["name"], "orphaned (PR is closed)"))
        elif is_expired(e["last_activity"], now, ttl_hours):
            plan.append((e["name"], f"expired (older than {ttl_hours}h)"))
    return plan
