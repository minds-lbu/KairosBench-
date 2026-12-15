#!/usr/bin/env bash
# Benchmark 5: architectural resilience — kill an AI service mid-load and
# observe failure propagation, isolation, and recovery through the telemetry.
#
# Protocol:
#   1. Start steady load in another terminal (k6 b1_latency.js).
#   2. Run this script. It kills the target, waits, restarts it, and stamps
#      timestamps you can align against Grafana/Tempo.
#   3. Repeat with AI_FAILURE_MODE=fail_open and fail_closed (docker compose
#      up -d llm-gateway after changing .env) — that contrast is the finding.
set -euo pipefail
TARGET=${1:-rag-service}          # rag-service | mock-llm | knowledge-service
OUTAGE_SECONDS=${2:-60}

echo "$(date -Is) KILL ${TARGET}"
docker compose kill "${TARGET}"
sleep "${OUTAGE_SECONDS}"
echo "$(date -Is) RESTART ${TARGET}"
docker compose up -d "${TARGET}"
echo "$(date -Is) DONE — align these timestamps with your dashboards"
