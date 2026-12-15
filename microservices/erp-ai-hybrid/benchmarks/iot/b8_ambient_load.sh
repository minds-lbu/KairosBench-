#!/usr/bin/env bash
#
# Benchmark 8 — ambient telemetry load as an orthogonal experimental factor.
#
# Deliberately reuses benchmarks/k6/b1_latency.js UNCHANGED. That is the whole value of
# this benchmark: it answers the reviewer question "do your findings hold when the mesh
# is not otherwise idle?" without introducing a new workload model whose results would
# not be comparable with everything already collected.
#
# Note the open/closed-loop asymmetry: k6 VUs are closed-loop and back off under load;
# devices are open-loop and do not. The RQ2 saturation-point definition assumes the
# former and must be restated before reporting Class-C numbers.
set -euo pipefail

SIM="${SIM:-http://localhost:8005}"
GW="${GW:-http://localhost:8080}"
RATES="${RATES:-0 100 1000}"
RESULTS="${RESULTS:-benchmarks/results}"
WARMUP="${WARMUP:-60}"

mkdir -p "$RESULTS"

set_rate() {
  curl -sf -X POST "$SIM/control" -H 'Content-Type: application/json' \
    -d "{\"rate\": $1}" >/dev/null
}

for rate in $RATES; do
  echo "== ambient telemetry at ${rate} msg/s =="
  set_rate "$rate"

  echo "-- warm-up ${WARMUP}s at the new rate (discarded)"
  sleep "$WARMUP"

  STAMP="$(date +%Y%m%dT%H%M%S)"
  OUT="$RESULTS/b8_rate${rate}_${STAMP}.json"
  k6 run -e GW="$GW" benchmarks/k6/b1_latency.js --summary-export "$OUT"

  # Edge-side loss and amplification for the same window — the RQ2/RQ3 rows.
  curl -sf http://localhost:8006/stats > "$RESULTS/b8_rate${rate}_${STAMP}_edge.json" || true
  echo "-- $OUT"
done

echo "-- restoring idle telemetry"
set_rate 0

echo
echo "Compare p95 per request class ACROSS rates. The hypothesis worth stating: the AI"
echo "layer holds threads and connections longest, so Classes A'/B should degrade"
echo "superlinearly relative to Class A as ambient ingest rises."
