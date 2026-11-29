import pytest
from forge import core


def test_env_name():
    assert core.env_name(42) == "pfg-pr-42"


@pytest.mark.parametrize("bad", [0, -1, "7", None, True])
def test_env_name_rejects_bad_pr(bad):
    with pytest.raises(ValueError):
        core.env_name(bad)


@pytest.mark.parametrize("name", ["postgres", "my-db", "pfg", "pfg-", "PFG-pr-1", "pfg-pr-1; rm -rf /"])
def test_guard_refuses_non_sandbox_names(name):
    with pytest.raises(core.UnsafeTarget):
        core.guard(name)


def test_guard_accepts_pfg_names():
    assert core.guard("pfg-pr-12") == "pfg-pr-12"


def test_ttl_boundary():
    # exactly 24h old is not expired, one second more is
    assert core.is_expired("2026-11-28T10:00:00", "2026-11-29T10:00:00", 24) is False
    assert core.is_expired("2026-11-28T10:00:00", "2026-11-29T10:00:01", 24) is True


def test_quota_refuses_sixth_environment():
    existing = {f"pfg-pr-{i}" for i in range(1, 6)}
    with pytest.raises(core.QuotaExceeded):
        core.check_quota(existing, "pfg-pr-6", 5)


def test_quota_allows_update_at_limit():
    existing = {f"pfg-pr-{i}" for i in range(1, 6)}
    core.check_quota(existing, "pfg-pr-3", 5)  # must not raise


def test_gc_plan_expired_orphaned_and_untouched():
    now = "2026-11-29T12:00:00"
    envs = [
        {"name": "pfg-pr-1", "pr": 1, "last_activity": "2026-11-29T11:00:00"},  # fresh, open
        {"name": "pfg-pr-2", "pr": 2, "last_activity": "2026-11-27T11:00:00"},  # old, open -> expired
        {"name": "pfg-pr-3", "pr": 3, "last_activity": "2026-11-29T11:30:00"},  # fresh, closed -> orphaned
        {"name": "postgres", "pr": 4, "last_activity": "2020-01-01T00:00:00"},  # foreign -> never touched
    ]
    plan = core.gc_plan(envs, now, 24, open_prs={1, 2})
    assert [n for n, _ in plan] == ["pfg-pr-2", "pfg-pr-3"]
    assert "expired" in plan[0][1] and "orphaned" in plan[1][1]
