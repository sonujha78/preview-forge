import os, sys, glob
import psycopg

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
        c.commit()
        done = {r[0] for r in c.execute("SELECT name FROM schema_migrations").fetchall()}
        for path in sorted(glob.glob(os.path.join(HERE, "migrations", "*.sql"))):
            name = os.path.basename(path)
            if name in done:
                continue
            try:
                c.execute(open(path).read())
                c.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (name,))
                c.commit()
                print("applied", name)
            except Exception:
                c.rollback()
                print(f"migration failed: {name}", file=sys.stderr)
                sys.exit(1)
    print("migrations up to date")


if __name__ == "__main__":
    main()
