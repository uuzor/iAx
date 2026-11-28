#!/usr/bin/env bash
# Demo: submit one research job and poll it. Usage: scripts/demo.sh [WORKER_URL]
set -euo pipefail
WORKER="${1:-http://localhost:8080}"

echo "== health =="
curl -sf "$WORKER/health"

echo; echo "== submit =="
JOB=$(curl -sf -X POST "$WORKER/jobs" \
  -H 'Content-Type: application/json' \
  -d '{"question":"Grants for first-generation CS students, Fall 2027"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["job_id"])')
echo "job: $JOB"

echo "== poll (6 x 10s) =="
for _ in 1 2 3 4 5 6; do
  sleep 10
  curl -sf "$WORKER/jobs/$JOB"; echo
done
