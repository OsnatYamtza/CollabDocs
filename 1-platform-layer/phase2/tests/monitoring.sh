#!/usr/bin/env bash
# Acceptance 7 (FR4, NFR3): application errors are visible in the monitoring solution.
# Stops PostgreSQL so requests return 503, then checks that Prometheus fires the
# High5xxRate alert within 5 minutes of the first error. Restarts PostgreSQL at the end.
set -euo pipefail
cd "$(dirname "$0")/.."

BASE=http://localhost
PROMETHEUS=http://localhost:9090
LIMIT=300   # NFR3: 5 minutes

alert_firing() {
    curl -fs "$PROMETHEUS/api/v1/alerts" | grep -q '"alertname":"High5xxRate".*"state":"firing"'
}

restore() { docker compose start postgres > /dev/null; }
trap restore EXIT

echo "== Acceptance 7: a 5xx spike is detected by monitoring =="
alert_firing && { echo "FAIL: alert already firing before the test"; exit 1; }

docker compose stop postgres
start=$(date +%s)
echo "postgres stopped; sending requests that return 503..."

while true; do
    # A few requests per second, all failing with 503 while storage is down
    for _ in 1 2 3 4 5; do curl -s -o /dev/null "$BASE/healthz"; done
    elapsed=$(( $(date +%s) - start ))
    if alert_firing; then
        echo "PASS: High5xxRate alert firing after $elapsed seconds (limit: $LIMIT)"
        echo "      visible at $PROMETHEUS/alerts and in Grafana (http://localhost:3000)"
        exit 0
    fi
    if [ "$elapsed" -gt "$LIMIT" ]; then
        echo "FAIL: alert not firing after $LIMIT seconds"
        exit 1
    fi
    sleep 1
done
