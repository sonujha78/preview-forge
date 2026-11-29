import os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

pytestmark = pytest.mark.skipif("PFG_INTEGRATION" not in os.environ,
                                reason="needs a real database (run scripts/test.sh)")


@pytest.fixture(scope="module")
def client():
    import migrate
    migrate.main()
    from app import app
    return app.test_client()


def test_migrations_are_idempotent(client):
    import migrate
    migrate.main()  # second run must not fail


def test_crud_flow(client):
    r = client.post("/tasks", json={"title": "integration task", "priority": 1})
    assert r.status_code == 201
    tid = r.get_json()["id"]
    assert client.put(f"/tasks/{tid}", json={"done": True}).get_json()["done"] is True
    assert any(t["id"] == tid for t in client.get("/tasks").get_json())
    assert client.delete(f"/tasks/{tid}").status_code == 204
    assert client.delete(f"/tasks/{tid}").status_code == 404


def test_healthz_ok_with_db(client):
    assert client.get("/healthz").status_code == 200
