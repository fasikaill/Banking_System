#!/usr/bin/env sh
# Run synthetic banking client traffic from a GNS3 branch node across the WAN topology.
# Usage: BRANCH_ID=BR-01 API_URL=http://10.250.0.1:8000 ./run_branch_client.sh

set -eu

BRANCH_ID="${BRANCH_ID:-BR-01}"
API_URL="${API_URL:-http://10.250.0.1:8000}"
RATE="${RATE:-1.5}"
SEED="${SEED:-20261205}"

exec python3 -m generator.cli \
  --base-url "${API_URL}" \
  --branches "${BRANCH_ID}" \
  --rate "${RATE}" \
  --seed "${SEED}" \
  --enable-metrics-server \
  --metrics-port 9105
