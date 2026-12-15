#!/usr/bin/env bash
#
# Benchmark 7 — actuation path: Class C0 (deterministic rule) vs C1 (RAG decision).
#
# The paired contrast is the finding, not either run alone. Run BOTH classes, and repeat
# each under every failure mode you intend to report:
#
#   for mode in fail_open fail_closed; do
#     AI_FAILURE_MODE=$mode docker compose up -d iot-ingest
#     ./benchmarks/iot/b7_actuation.sh C0 120
#     ./benchmarks/iot/b7_actuation.sh C1 120
#   done
#
# Follows docs/experiment-protocol.md: 60 s warm-up discarded, then a measured window.
# Repeat >= 10 times per configuration in randomized order.
set -euo pipefail

CLASS="${1:-C1}"
DURATION="${2:-120}"
SIM="${SIM:-http://localhost:8005}"
RESULTS="${RESULTS:-benchmarks/results}"
WARMUP="${WARMUP:-60}"

case "$CLASS" in
  C0|C1) ;;
  # C2 (small multimodal model) and C3 (C2 escalating to C1's path) route through
  # llm-gateway to perception-service, which lives in the `multimodal` profile. Refuse to
  # measure an arm whose backend is absent: every decision would degrade through the
  # breaker and the run would silently measure the OutagePolicy instead of the model.
  C2|C3)
    PERCEPTION="${PERCEPTION:-http://localhost:8009}"
    curl -sf "$PERCEPTION/health" >/dev/null || {
      echo "perception-service is not up at $PERCEPTION — run 'make up-multimodal' first" >&2
      exit 3
    }
    curl -s "$PERCEPTION/health" | python3 -c \
      "import sys,json; h=json.load(sys.stdin); print('-- perception model', h['model']['version'], '· tau', h['policy']['tau'], '· placement', h.get('fusion_placement'))"
    ;;
  *)
    echo "usage: $0 <C0|C1|C2|C3> [duration_seconds]" >&2
    exit 2
    ;;
esac

mkdir -p "$RESULTS"

echo "== B7 actuation · request class $CLASS · ${DURATION}s measured =="

# The request class is a container-level setting, so switching it recreates iot-ingest.
IOT_REQUEST_CLASS="$CLASS" docker compose up -d iot-ingest
echo "-- waiting for iot-ingest to rejoin its consumer groups"
sleep 15

echo "-- warm-up ${WARMUP}s (discarded)"
curl -sf -X POST "$SIM/oracle/reset" >/dev/null
sleep "$WARMUP"

# Reset again so the warm-up decisions are excluded from the reported numbers.
curl -sf -X POST "$SIM/oracle/reset" >/dev/null
echo "-- measuring ${DURATION}s"
sleep "$DURATION"

STAMP="$(date +%Y%m%dT%H%M%S)"
OUT="$RESULTS/b7_${CLASS}_${STAMP}.json"
curl -sf "$SIM/oracle/report" > "$OUT"

echo "-- results:"
python3 -m json.tool < "$OUT"
echo "-- written to $OUT"
echo
echo "Report decision accuracy with its Wilson interval (not the latency machinery),"
echo "and belief-truth divergence in unit-minutes. See docs/iot/metrics-addendum.md."
