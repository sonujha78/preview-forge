import pytest
from forge import cli, core


def boom(*a, **k):
    raise AssertionError("docker must not be called")


def test_destroy_refuses_foreign_name(monkeypatch):
    monkeypatch.setattr(cli, "sh", boom)
    with pytest.raises(core.UnsafeTarget):
        cli.destroy("postgres")


def test_up_refuses_sixth_env_before_touching_docker(monkeypatch):
    monkeypatch.setattr(cli, "load", lambda: {f"pfg-pr-{i}": {} for i in range(1, 6)})
    monkeypatch.setattr(cli, "sh", boom)
    with pytest.raises(core.QuotaExceeded):
        cli.up(6, "branch", "abc")


def test_state_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "STATE", tmp_path / "s" / "envs.json")
    cli.save({"pfg-pr-1": {"pr": 1}})
    assert cli.load() == {"pfg-pr-1": {"pr": 1}}


def test_gc_dry_run_deletes_nothing(monkeypatch):
    state = {"pfg-pr-2": {"pr": 2, "last_activity": "2026-11-20T10:00:00"}}
    monkeypatch.setattr(cli, "load", lambda: state)
    monkeypatch.setattr(cli, "destroy", boom)
    plan = cli.gc(None, 24, False, "2026-11-29T12:00:00")
    assert [n for n, _ in plan] == ["pfg-pr-2"]
