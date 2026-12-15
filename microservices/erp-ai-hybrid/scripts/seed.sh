#!/usr/bin/env bash
# Seed reference data through the API gateway (authenticates first — the gateway
# enforces JWT unless GATEWAY_AUTH_ENABLED=false).
set -euo pipefail
GW=${GW:-http://localhost:8080}
USER=${AUTH_SEED_USER:-erp-admin}
PASS=${AUTH_SEED_PASSWORD:-erp-admin-pw}

echo "Authenticating as $USER..."
TOKEN=$(curl -sf -X POST "$GW/api/auth/login" -H 'Content-Type: application/json' \
  -d "{\"username\":\"$USER\",\"password\":\"$PASS\"}" \
  | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')
AUTH=(-H "Authorization: Bearer $TOKEN")

echo "Seeding customers..."
# Customer 1 is the benchmark account — GOLD tier, very high credit line so
# repeated benchmark orders never exhaust it.
curl -sf "${AUTH[@]}" -X POST "$GW/api/customers" -H 'Content-Type: application/json' \
  -d '{"name":"Benchmark Account","email":"bench@example.com","tier":"GOLD","creditLimit":1000000000}' > /dev/null
curl -sf "${AUTH[@]}" -X POST "$GW/api/customers" -H 'Content-Type: application/json' \
  -d '{"name":"Customer 2","email":"c2@example.com","tier":"SILVER","creditLimit":5000}' > /dev/null
curl -sf "${AUTH[@]}" -X POST "$GW/api/customers" -H 'Content-Type: application/json' \
  -d '{"name":"Customer 3","email":"c3@example.com","tier":"STANDARD","creditLimit":1000}' > /dev/null

echo "Seeding products + stock..."
for sku in SKU-100 SKU-200 SKU-300; do
  curl -sf "${AUTH[@]}" -X POST "$GW/api/products" -H 'Content-Type: application/json' \
    -d "{\"sku\":\"$sku\",\"name\":\"Product $sku\",\"description\":\"Catalog item $sku\",\"price\":19.99,\"taxRate\":0.08,\"category\":\"general\"}" > /dev/null
  curl -sf "${AUTH[@]}" -X POST "$GW/api/stock" -H 'Content-Type: application/json' \
    -d "{\"sku\":\"$sku\",\"quantity\":1000000,\"warehouse\":\"MAIN\",\"reorderThreshold\":1000}" > /dev/null
done

# Class C's shelves. iot-ingest reads the ERP's belief from inventory-service, and a SKU
# with no stock row is skipped without a log line: on a fresh database the IoT loop then
# detects nothing and every B7 report says 0 decisions. The partition (SKU-9xx), the shelf
# count and the starting units must match device-sim's fleet (ai/device-sim/simulator.py
# default_fleet), so read them from the same variables compose passes it.
IOT_SHELVES=${IOT_SHELVES:-2}
IOT_START_UNITS=${IOT_START_UNITS:-12}
echo "Seeding the IoT shelf partition (SKU-900..) at $IOT_START_UNITS units..."
for i in $(seq 0 $((IOT_SHELVES - 1))); do
  sku=$(printf 'SKU-9%02d' "$i")
  curl -sf "${AUTH[@]}" -X POST "$GW/api/stock" -H 'Content-Type: application/json'     -d "{\"sku\":\"$sku\",\"quantity\":$IOT_START_UNITS,\"warehouse\":\"MAIN\",\"reorderThreshold\":0}" > /dev/null
done
# If the simulator is already running, restart its fleet at the same units so the
# simulated ledger and the ERP's stock begin in agreement. Absent simulator: not an error.
curl -sf -m 3 -X POST "${SIM:-http://localhost:8005}/oracle/reset" > /dev/null 2>&1   && echo "  device-sim fleet reset to match" || true

echo "Creating a reference order (id 1) for the nl-lookup request class..."
curl -sf "${AUTH[@]}" -X POST "$GW/api/orders" -H 'Content-Type: application/json' \
  -d '{"customerId":1,"sku":"SKU-100","quantity":2}'
echo
echo "Seed complete."
