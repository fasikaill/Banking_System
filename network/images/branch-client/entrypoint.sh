#!/bin/sh
# Configure the client NIC from environment variables, optionally start the
# traffic generator, then leave an interactive shell on the GNS3 console.
#
# Required env: CLIENT_IP (CIDR, e.g. 10.252.1.10/24), CLIENT_GW, BRANCH_ID
# Optional env: API_URL (default http://10.250.0.1:8000), RATE, RUN_GENERATOR=1
set -eu

: "${CLIENT_IP:?CLIENT_IP must be set (CIDR)}"
: "${CLIENT_GW:?CLIENT_GW must be set}"
: "${BRANCH_ID:?BRANCH_ID must be set}"

ip link set eth0 up
ip addr replace "$CLIENT_IP" dev eth0
ip route replace default via "$CLIENT_GW"
echo "[lab] ${BRANCH_ID}: eth0=${CLIENT_IP} default via ${CLIENT_GW}"

if [ "${RUN_GENERATOR:-0}" = "1" ]; then
  mkdir -p /var/log
  BRANCH_ID="$BRANCH_ID" API_URL="${API_URL:-http://10.250.0.1:8000}" RATE="${RATE:-1.5}" \
    nohup /opt/lab/run_branch_client.sh >> /var/log/generator.log 2>&1 &
  echo "[lab] generator started (log: /var/log/generator.log, metrics :9105)"
else
  echo "[lab] generator NOT started. Run: BRANCH_ID=${BRANCH_ID} /opt/lab/run_branch_client.sh"
fi
exec /bin/sh
