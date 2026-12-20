#!/usr/bin/env sh
# Run synthetic banking client traffic from a GNS3 branch node across the WAN topology.
# Supports both fleet mode (3 tellers + 2 ATMs with live control API on :9106)
# and legacy single-worker mode (FLEET_MODE=0).
set -eu

BRANCH_ID="${BRANCH_ID:-BR-01}"
API_URL="${API_URL:-http://10.250.0.1:8000}"
RATE="${RATE:-0.5}"
SEED="${SEED:-20261205}"
FLEET_MODE="${FLEET_MODE:-1}"
METRICS_PORT="${METRICS_PORT:-9105}"
CONTROL_PORT="${CONTROL_PORT:-9106}"

if [ "${FLEET_MODE}" = "1" ] && python3 -c "import generator.fleet_cli" >/dev/null 2>&1; then
  exec python3 -m generator.fleet_cli \
    --base-url "${API_URL}" \
    --branch "${BRANCH_ID}" \
    --default-rate "${RATE}" \
    --seed "${SEED}" \
    --metrics-port "${METRICS_PORT}" \
    --control-port "${CONTROL_PORT}" \
    "$@"
fi

exec python3 -m generator.cli \
  --base-url "${API_URL}" \
  --branches "${BRANCH_ID}" \
  --rate "${RATE}" \
  --seed "${SEED}" \
  --enable-metrics-server \
  --metrics-port "${METRICS_PORT}" \
  "$@"
