# Preview Forge

Self-service preview environments: every pull request gets its own isolated app, its own database and its own URL, and the environment is destroyed automatically when it is no longer needed.

Everything runs locally with Docker and in GitHub Actions. No paid cloud services.

## Why I built this

A team of six developers shares one "staging" server, and the same things happen every week: two people deploy different branches at the same time and break each other's test, a reviewer cannot try a pull request without running it locally, test data is old and shared, and staging is never cleaned.

Preview Forge gives every pull request a short-lived, isolated environment, and removes it by itself. The work has two parts, like a real platform team job:

- **Development:** a small REST service (task board API) with a database, migrations, seed data and tests.
- **DevOps:** a `forge` CLI, a Compose template per environment, a reverse proxy that routes by pull request number, safe cleanup, failure drills and CI.

## Architecture

```mermaid
flowchart LR
    DEV[Developer / PR] -->|forge up 42 branch| F[forge CLI<br/>python]
    F -->|reads and writes under lock| S[(state/envs.json)]
    F -->|docker compose -p pfg-pr-42| E1
    F -->|docker compose -p pfg-pr-43| E2
    subgraph E1[pfg-pr-42]
        A1[app] --> D1[(own postgres<br/>own volume)]
        I1[init: migrate + seed] --> D1
    end
    subgraph E2[pfg-pr-43]
        A2[app] --> D2[(own postgres<br/>own volume)]
        I2[init: migrate + seed] --> D2
    end
    T[pfg-traefik :22000] -->|Host pr-42.localhost| A1
    T -->|Host pr-43.localhost| A2
    B[Browser / curl] --> T
    CI[GitHub Actions] -->|tests, replay drills, verify ground truth| R[results/drills.json<br/>reports/drills.md]
```

## What the `forge` CLI does

| Command | What it does |
|---|---|
| `python -m forge up <pr> <branch> --sha <sha>` | Builds the image, creates an isolated stack (app + own database), runs migrations, seeds data, waits for health, prints the URL |
| `python -m forge update <pr> <branch> --sha <sha>` | Redeploys a new commit. Migrations run first, so a bad migration never touches the running app |
| `python -m forge down <pr>` | Destroys containers, network, volume and image. Safe to run twice |
| `python -m forge list` | Shows every environment with PR, branch, commit, age, status and health |
| `python -m forge logs <pr>` | Shows the init and app logs of one environment |
| `python -m forge gc` | Plans the removal of orphaned (PR closed) and expired (older than 24 h) environments. Dry-run by default, `--delete` is needed to really delete |

## Safety rules

- Every destructive action goes through one guard (`forge/core.py`). A name that does not match `pfg-...` is refused, so `forge` can never delete someone else's container.
- Names and ports are unique: prefix `pfg-`, ports from 22000 (proxy on 22000).
- Maximum 5 environments. The sixth `up` is refused before Docker is touched.
- Each environment has a memory limit (256 MB) and a CPU limit (0.5) per service.
- Database passwords are generated per environment, read back from the container when needed, and never written to the state file, logs or reports.
- `forge up` is idempotent: running it twice for the same PR updates the environment, it does not create a second one.

## The application

A task board API (Flask + PostgreSQL) in `app/`:

- `GET/POST /tasks`, `PUT/DELETE /tasks/<id>`, `GET /healthz`, `GET /version` (returns the git commit baked into the image).
- SQL migrations in `app/migrations/` with a `schema_migrations` table, so running them twice is safe.
- A seed script that fills a new database with 5 demo tasks, and skips if data already exists.
- JSON logs.
- Multi-stage Dockerfile, runs as a non-root user (`appuser`, uid 999).

## Failure drills

I wrote the expected result of every drill first (`scenarios/drills_ground_truth.yaml`), then injected the failure with `scripts/drills.py` and compared. Results are recorded in `results/drills.json` and the report is in `reports/drills.md`.

| Drill | Failure | Expected behaviour |
|---|---|---|
| migration_fails | A PR carries an invalid SQL migration | update exits non-zero, status `failed`, the old version is still served, and a fixed push recovers |
| app_crash | App process dies after start | Restart count goes up and the app is healthy again |
| parallel_up | Two PRs are created at the same moment | Both succeed, both are healthy, both are listed, data is separate |
| down_twice | `down` is run twice | Second run exits 0 and no resource is left over |
| ttl_gc | One environment is 2 days old, one is fresh | `gc` removes only the expired one |
| foreign_name_refused | A non-`pfg-` container exists | `destroy` refuses, and `gc` never touches it |
| quota_refused | Five environments already exist | The sixth is refused and nothing is created |

### Final run

```
drill: migration_fails
   {'update_exit_nonzero': True, 'status_failed': True, 'old_version_still_served': True, 'recovers_after_fix': True}
drill: app_crash
   {'restart_count_increased': True, 'healthy_again': True}
drill: parallel_up
   {'both_exit_zero': True, 'both_healthy': True, 'both_listed': True, 'separate_data': True}
drill: down_twice
   {'second_exit_zero': True, 'all_resources_gone': True}
drill: ttl_gc
   {'expired_removed': True, 'fresh_kept': True}
drill: foreign_name_refused
   {'destroy_refused': True, 'decoy_untouched_by_gc': True}
drill: quota_refused
   {'sixth_refused': True, 'no_container_created': True}
OK   migration_fails
OK   app_crash
OK   parallel_up
OK   down_twice
OK   ttl_gc
OK   foreign_name_refused
OK   quota_refused
verify exit: 0
```

### Bugs the drills found

The first full run failed 3 of 7 drills. That was the point of writing the drills.

1. **Bad migration took the app down** (`old_version_still_served: False`). `up` started the new containers before knowing if the migration worked. Fix: for an existing environment the migration now runs first as a separate one-off container; if it fails the running app is not touched and the status is marked `failed`.
2. **Race on the state file** (`both_listed: False`). Two `forge up` processes read the same file and one entry overwrote the other. Fix: a file lock around every write.
3. **The crash drill itself was wrong.** `docker kill` is treated by Docker as a manual stop, so the restart policy correctly does nothing. Fix: crash the process from inside the container (SIGTERM to PID 1), which behaves like a real crash.

## Other problems I hit and fixed

- `psycopg-binary==3.2.3` has no build for Python 3.14, so pip failed. I loosened the pin to a range.
- A unit test expected `503` from `/healthz` when the database is down, but the test script exports a real `DATABASE_URL`, so the database was up. The test now sets a broken URL itself.
- Traefik answered `404` for every request. Its log showed `routerName=${NAME}`: Docker Compose substitutes variables in label values, but not in label keys, so both environments got the same literal router name and Traefik rejected both. Fix: no variables in label keys; the host name comes from a value label (`pfg.host`) and a Traefik default rule.
- The first CI run failed because the replayed report listed checks in a different order than the recorded run. `git diff --exit-code reports/` caught it. Fix: the report is always written in sorted order.

## Tests

24 tests run without Docker (CLI logic, naming, TTL boundary, quota, gc plan, safety guard, state file, API validation), plus 3 integration tests that run against a real PostgreSQL container (`scripts/test.sh`: it creates a throwaway database and always removes it).

```
24 passed, 3 skipped      (without a database; the 3 skipped need scripts/test.sh)
6 passed                  (scripts/test.sh, unit + integration against real Postgres)
```

Worked examples that are tested: an environment exactly 24 h old is not expired, one second more is; the sixth environment is refused while an update of an existing one at the limit is allowed; `postgres`, `my-db`, `PFG-pr-1` and a name with `; rm -rf /` are all refused by the guard.

## CI

`.github/workflows/ci.yml` runs on every push: tests with a real PostgreSQL service, then it regenerates the drill report from the recorded results (it fails if it differs from the committed one), and verifies every drill against the ground truth.

CI proof, from the Actions run history:

| Run | Commit | Result |
|---|---|---|
| #1 | ci: tests with real Postgres, replay recorded drills, verify against ground truth | failed (report order bug, see above) |
| #2 | fix: sort checks in drill report so replay is deterministic | passed |
| #3 | test: deliberately break expected result to prove CI fails | failed on purpose |
| #4 | Revert "test: deliberately break expected result to prove CI fails" | passed |

Run #3 added an extra expectation to one drill in the ground truth, so `verify` failed (`FAIL quota_refused`, exit code 1). After the revert it passed again.

## Build log (step by step)

1. **Repository:** public repo, MIT license, topics, project skeleton and `.gitignore`.
2. **Demo app:** Flask + PostgreSQL task board with migrations, seed and JSON logs. Tested by hand against a throwaway Postgres container. Added a multi-stage, non-root Dockerfile (checked: the container runs as `appuser`, uid 999).
3. **App tests:** unit tests and integration tests against a real Postgres container, run by `scripts/test.sh`.
4. **forge core:** pure logic with tests: environment naming, safety guard, TTL, quota and the gc plan.
5. **Compose template and proxy:** one template per environment (app, own database, init job) and a Traefik proxy on port 22000 that routes `pr-<n>.localhost`. Checked with two environments at once: the first had 6 tasks (one added only there), the second 5, so the data is separate.
6. **forge CLI:** `up`, `update`, `down`, `list`, `logs`, `gc`. Live check: updating a PR kept its data and deployed the new commit, `gc` dry-run deleted nothing, `down` twice was safe, and the guard refused `postgres`.
7. **Failure drills:** 7 drills with a ground truth, a runner and a verifier. First run found 3 real bugs, all fixed (see above).
8. **CI:** GitHub Actions with a Postgres service, replay and verify. Proved once by breaking an expectation on purpose.
9. **README, LinkedIn post and summary image.**

## What I learned

- Writing the failure drills was the most useful part: they found a state-file race, an unsafe update order and a wrong test, none of which showed up in normal use.
- A cleanup tool needs a single guard that every destructive action passes through, and a dry-run default.
- Idempotent commands (`up` twice, `down` twice) make a platform tool safe for people and for CI.
- Small details matter: Compose does not substitute variables in label keys, and `docker kill` is not a crash.

## Run it yourself

```bash
git clone https://github.com/sonujha78/preview-forge.git
cd preview-forge
python3 -m venv .venv && source .venv/bin/activate
pip install -r app/requirements.txt -r requirements-dev.txt
python -m pytest -q          # unit tests
./scripts/test.sh            # plus integration tests (needs Docker)

python -m forge up 42 my-branch --sha abc1234
curl -H "Host: pr-42.localhost" localhost:22000/tasks
python -m forge list
python -m forge down 42

python scripts/drills.py run      # all failure drills (about 5 minutes)
python scripts/drills.py verify
```

## Project layout

```
app/          task board API, migrations, seed, Dockerfile
forge/        CLI (cli.py) and safe core logic (core.py)
config/       env.compose.yml (one environment) and proxy.compose.yml (Traefik)
scenarios/    drills_ground_truth.yaml (expected results)
scripts/      test.sh (integration tests), drills.py (failure drills)
results/      recorded drill results (JSON)
reports/      generated drill report
tests/        unit and integration tests
.github/      CI workflow
```

## License

MIT
