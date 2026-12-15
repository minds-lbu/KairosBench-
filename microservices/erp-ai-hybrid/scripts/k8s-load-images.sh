#!/usr/bin/env bash
# Side-load the locally-built service images into every kind node's containerd.
#
# There is no registry in this setup: `docker compose build` puts the images in the
# host Docker daemon, but the kind nodes each run their own containerd and cannot
# see them. Without this step every pod sits in ErrImagePull, because
# `erp-ai-hybrid-*:latest` exists nowhere the kubelet can reach.
#
# Namespace `k8s.io` is the one the kubelet reads; importing into containerd's
# default namespace would appear to succeed and still leave pods unable to start.
#
# Usage: ./scripts/k8s-load-images.sh [image ...]   (default: all 14 service images)
set -euo pipefail

IMAGES=("$@")
if [ ${#IMAGES[@]} -eq 0 ]; then
  IMAGES=(
    erp-ai-hybrid-api-gateway:latest
    erp-ai-hybrid-auth-service:latest
    erp-ai-hybrid-customer-service:latest
    erp-ai-hybrid-product-service:latest
    erp-ai-hybrid-inventory-service:latest
    erp-ai-hybrid-order-service:latest
    erp-ai-hybrid-llm-gateway:latest
    erp-ai-hybrid-knowledge-service:latest
    erp-ai-hybrid-rag-service:latest
    erp-ai-hybrid-rag-worker:latest
    erp-ai-hybrid-mock-llm:latest
    erp-ai-hybrid-local-llm:latest
    # Multimodal track (k8s/ai-services/20-multimodal.yaml). Built by
    # `docker compose --profile multimodal build`; plain `make build` skips profiles.
    erp-ai-hybrid-perception-service:latest
    erp-ai-hybrid-tools-mcp:latest
  )
fi

# Only nodes that actually schedule pods need the images.
mapfile -t NODES < <(docker ps --filter "ancestor=kindest/node:v1.31.1" --format '{{.Names}}')
if [ ${#NODES[@]} -eq 0 ]; then
  echo "error: no kind nodes found (is the cluster running?)" >&2
  exit 1
fi

echo "Nodes: ${NODES[*]}"
echo "Images: ${#IMAGES[@]}"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

for img in "${IMAGES[@]}"; do
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    echo "  !! $img not built locally — run 'make build' first" >&2
    exit 1
  fi
  tar="$TMP/$(echo "$img" | tr '/:' '__').tar"
  echo "==> $img"
  docker save "$img" -o "$tar"
  for node in "${NODES[@]}"; do
    # --all-platforms keeps ctr from rejecting the single-arch tarball on a
    # multi-arch-aware containerd.
    docker exec -i "$node" ctr --namespace=k8s.io images import --all-platforms - < "$tar"
    echo "    loaded into $node"
  done
  rm -f "$tar"
done

echo "All images loaded."
