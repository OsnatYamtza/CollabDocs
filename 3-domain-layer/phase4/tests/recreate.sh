#!/usr/bin/env bash
# Tests that stop or recreate containers, so they run on the host, not in a container:
#   acceptance 2 (FR2): documents survive recreating all containers
#   acceptance 4 (FR4): /healthz detects that storage is unavailable
set -euo pipefail
cd "$(dirname "$0")/.."

BASE=http://localhost

fail() { echo "FAIL: $1"; exit 1; }

# Wait up to 60 seconds for /healthz to return 200
wait_healthy() {
    for _ in $(seq 1 60); do
        if curl -fs "$BASE/healthz" > /dev/null; then return 0; fi
        sleep 1
    done
    fail "not healthy after 60 seconds"
}

# Read a field from a flat JSON response, e.g. json_field id '{"id":"abc"}'
json_field() {
    echo "$2" | grep -o "\"$1\":[^,}]*" | head -1 | cut -d: -f2- | tr -d '"'
}

echo "== Acceptance 2: documents survive container recreation =="
wait_healthy

# Phase 2: every document request needs a token, so register a user first
email="recreate-$(date +%s%N)@example.com"
reg=$(curl -fs -X POST "$BASE/api/auth/register" -H 'Content-Type: application/json' \
    -d "{\"email\":\"$email\",\"password\":\"password123\"}")
auth="Authorization: Bearer $(json_field token "$reg")"

doc=$(curl -fs -X POST "$BASE/api/documents" -H "$auth" -H 'Content-Type: application/json' -d '{"title":"Recreate test"}')
id=$(json_field id "$doc")
curl -fs -X PUT "$BASE/api/documents/$id" -H "$auth" -H 'Content-Type: application/json' \
    -d '{"content":"survives recreation","version":1}' > /dev/null
echo "created document $id"

docker compose down
docker compose up -d
start=$(date +%s)
wait_healthy
echo "healthy again after $(( $(date +%s) - start )) seconds"

after=$(curl -fs -H "$auth" "$BASE/api/documents/$id") || fail "document $id is gone"
[ "$(json_field content "$after")" = "survives recreation" ] || fail "content changed: $after"
echo "PASS: document and content are still present"

echo
echo "== Acceptance 4: /healthz detects storage unavailable =="
docker compose stop postgres
code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/healthz")
[ "$code" = "503" ] || fail "expected 503 with postgres stopped, got $code"
echo "PASS: /healthz returned 503 while postgres was stopped"

docker compose start postgres
start=$(date +%s)
wait_healthy
echo "PASS: /healthz healthy again after $(( $(date +%s) - start )) seconds"
