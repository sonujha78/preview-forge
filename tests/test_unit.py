import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
os.environ.setdefault("DATABASE_URL", "postgresql://x:x@localhost:1/x")
from app import app

c = app.test_client()


def test_version_endpoint():
    assert c.get("/version").get_json()["version"]


def test_create_task_requires_title():
    r = c.post("/tasks", json={"title": "   "})
    assert r.status_code == 400


def test_healthz_reports_503_when_db_down(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x:x@localhost:1/x")
    assert c.get("/healthz").status_code == 503
