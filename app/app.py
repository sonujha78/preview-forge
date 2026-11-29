import os, json, time, logging
from flask import Flask, request, jsonify
import psycopg
from psycopg.rows import dict_row


class JsonFmt(logging.Formatter):
    def format(self, r):
        return json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "level": r.levelname, "msg": r.getMessage()})


h = logging.StreamHandler()
h.setFormatter(JsonFmt())
log = logging.getLogger("taskboard")
log.addHandler(h)
log.setLevel(logging.INFO)

app = Flask(__name__)


def db():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


@app.after_request
def access_log(resp):
    log.info(f"{request.method} {request.path} {resp.status_code}")
    return resp


@app.route("/healthz")
def healthz():
    try:
        with db() as c:
            c.execute("SELECT 1")
        return "ok\n"
    except Exception:
        return "db unavailable\n", 503


@app.route("/version")
def version():
    return jsonify(version=os.getenv("GIT_SHA", "dev"))


@app.route("/tasks", methods=["GET"])
def list_tasks():
    with db() as c:
        rows = c.execute("SELECT id, title, done, priority FROM tasks ORDER BY id").fetchall()
    return jsonify(rows)


@app.route("/tasks", methods=["POST"])
def create_task():
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()
    if not title:
        return jsonify(error="title is required"), 400
    with db() as c:
        row = c.execute("INSERT INTO tasks (title, priority) VALUES (%s, %s) RETURNING id, title, done, priority",
                        (title, int(data.get("priority", 3)))).fetchone()
    return jsonify(row), 201


@app.route("/tasks/<int:tid>", methods=["PUT"])
def update_task(tid):
    data = request.get_json(silent=True) or {}
    with db() as c:
        row = c.execute("UPDATE tasks SET title = COALESCE(%s, title), done = COALESCE(%s, done), "
                        "priority = COALESCE(%s, priority) WHERE id = %s RETURNING id, title, done, priority",
                        (data.get("title"), data.get("done"), data.get("priority"), tid)).fetchone()
    if not row:
        return jsonify(error="not found"), 404
    return jsonify(row)


@app.route("/tasks/<int:tid>", methods=["DELETE"])
def delete_task(tid):
    with db() as c:
        n = c.execute("DELETE FROM tasks WHERE id = %s", (tid,)).rowcount
    return ("", 204) if n else (jsonify(error="not found"), 404)
