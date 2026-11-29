#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=pfg-test-db
PW=$(openssl rand -hex 8)
trap 'docker rm -f -v $NAME > /dev/null 2>&1 || true' EXIT
docker run -d --name $NAME -e POSTGRES_USER=pfg -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=pfg -p 22001:5432 postgres:16-alpine > /dev/null
until docker exec $NAME pg_isready -U pfg > /dev/null 2>&1; do sleep 1; done
export DATABASE_URL="postgresql://pfg:$PW@localhost:22001/pfg"
export PFG_INTEGRATION=1
python -m pytest -q
