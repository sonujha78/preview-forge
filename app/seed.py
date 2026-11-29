import os
import psycopg

TASKS = [("Write release notes", 2), ("Fix login bug", 1), ("Update dependencies", 3),
         ("Review pull request", 2), ("Plan next sprint", 3)]

with psycopg.connect(os.environ["DATABASE_URL"]) as c:
    n = c.execute("SELECT count(*) FROM tasks").fetchone()[0]
    if n == 0:
        for title, prio in TASKS:
            c.execute("INSERT INTO tasks (title, priority) VALUES (%s, %s)", (title, prio))
        print(f"seeded {len(TASKS)} tasks")
    else:
        print("seed skipped (data already present)")
