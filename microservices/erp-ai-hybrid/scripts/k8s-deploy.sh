#!/usr/bin/env bash
# Deploy the full testbed to Kubernetes: observability | microservice | ai-services.
#
# Two ConfigMaps are generated here rather than checked in as YAML, so there is
# exactly one source of truth shared with the compose stack:
#   grafana-dashboards <- observability/grafana/provisioning/dashboards/  (provider + JSON)
#   knowledge-corpus   <- data/knowledge/*.md                            (RAG seed corpus)
# Hand-copying either into a manifest is how compose and k8s silently drift apart
# and start producing different numbers.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "==> Namespaces"
kubectl apply -f k8s/00-namespaces.yaml

echo "==> Observability (the measurement instrument — up first, so it sees the rest boot)"
# Generated from the same files the compose stack bind-mounts.
kubectl create configmap grafana-dashboards \
  --namespace observability \
  --from-file=observability/grafana/provisioning/dashboards/ \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f k8s/observability/

echo "==> ERP (microservice)"
kubectl apply -f k8s/microservice/

echo "==> AI layer (ai-services)"
kubectl create configmap knowledge-corpus \
  --namespace ai-services \
  --from-file=data/knowledge/ \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f k8s/ai-services/

echo "==> NetworkPolicies (single AI choke point)"
kubectl apply -f k8s/30-networkpolicies.yaml

# Every locally-built image is tagged :latest with imagePullPolicy: IfNotPresent, so a
# rebuilt image leaves the Deployment spec byte-identical. `kubectl apply` sees no change,
# creates no new ReplicaSet, and `rollout status` then reports success against the pods
# that were already running — a redeploy that quietly deploys nothing, and reports that it
# worked. The same applies to a ConfigMap edit: envFrom is read at container start, so
# changing erp-config does not restart anything either.
#
# Restarting explicitly is what makes `make build && make k8s-load && make k8s-up` mean
# what it looks like it means. Only the locally-built tiers are restarted: postgres, kafka
# and the observability stack run pinned upstream images, and bouncing the instrument (or
# the database) to pick up a service rebuild would be both pointless and destructive.
#
# Selected by `tier`, not by namespace: postgres carries no tier label and kafka is a
# StatefulSet, so both are left alone — restarting the database to pick up a service
# rebuild would bounce every JPA connection for nothing.
echo "==> Restarting the locally-built tiers onto the freshly loaded images"
kubectl -n microservice rollout restart deploy -l tier=erp
kubectl -n ai-services  rollout restart deploy -l tier=ai

echo
echo "==> Waiting for rollouts (Spring Boot + the OTel agent take a while)..."
kubectl -n observability rollout status deploy/otel-collector --timeout=180s
kubectl -n observability rollout status deploy/tempo          --timeout=180s
kubectl -n observability rollout status deploy/prometheus     --timeout=180s
kubectl -n observability rollout status deploy/grafana        --timeout=180s

kubectl -n microservice rollout status deploy/postgres        --timeout=180s
kubectl -n microservice rollout status statefulset/kafka      --timeout=180s
for s in auth-service customer-service product-service inventory-service order-service llm-gateway api-gateway; do
  kubectl -n microservice rollout status "deploy/$s" --timeout=300s
done

# ollama is deliberately absent: it is opt-in (k8s/optional/ollama.yaml), because
# this Docker VM cannot hold a resident LLM plus the stack without OOM risk.
for s in knowledge-service mock-llm local-llm rag-service rag-worker perception-service tools-mcp; do
  kubectl -n ai-services rollout status "deploy/$s" --timeout=300s
done

echo
echo "Deployed. LLM backend = mock-llm (controlled baseline)."
echo "Next:"
echo "  make k8s-forward   # port-forward gateway/grafana/prometheus/tempo to localhost"
echo "  make k8s-seed      # seed reference data through the gateway"
