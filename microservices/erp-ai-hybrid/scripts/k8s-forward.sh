#!/usr/bin/env bash
# Port-forward the cluster onto the SAME localhost ports the compose stack used.
#
# That is the whole point of this script: seed.sh, trace_metrics.py, and every k6
# benchmark in the Makefile hardcode localhost:8080 / :3200. Mapping the cluster
# onto the identical ports means the entire benchmark harness runs against
# Kubernetes unchanged — no forked scripts, no second set of numbers to reconcile.
#
# The compose stack must be down first (`make down`) or these ports are taken.
#
# Ctrl-C stops all forwards.
set -euo pipefail

cleanup() {
  echo
  echo "Stopping port-forwards..."
  kill 0 2>/dev/null || true
}
trap cleanup EXIT INT TERM

kubectl -n microservice  port-forward svc/api-gateway 8080:8080 &
kubectl -n observability port-forward svc/grafana     3000:3000 &
kubectl -n observability port-forward svc/prometheus  9090:9090 &
kubectl -n observability port-forward svc/tempo       3200:3200 &

sleep 2
cat <<'EOF'

  Gateway:    http://localhost:8080
  Grafana:    http://localhost:3000
  Prometheus: http://localhost:9090
  Tempo:      http://localhost:3200

Benchmarks now run unchanged, e.g.:
  make seed
  make bench-b1
  make bench-b2

Ctrl-C to stop.
EOF

wait
