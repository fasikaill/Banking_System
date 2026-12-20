#!/bin/sh
# Configure the client NIC with primary management IP plus virtual teller/ATM IPs,
# optionally start the fleet simulator (3 tellers + 2 ATMs) or single generator,
# then leave an interactive shell on the GNS3 console.
set -eu

: "${CLIENT_IP:?CLIENT_IP must be set (CIDR)}"
: "${CLIENT_GW:?CLIENT_GW must be set}"
: "${BRANCH_ID:?BRANCH_ID must be set}"

ip link set eth0 up
ip addr replace "$CLIENT_IP" dev eth0

if [ -n "${DEVICE_IPS:-}" ]; then
  OLD_IFS="$IFS"
  IFS=','
  for dip in $DEVICE_IPS; do
    if [ -n "$dip" ]; then
      ip addr replace "$dip" dev eth0
    fi
  done
  IFS="$OLD_IFS"
fi

ip route replace default via "$CLIENT_GW"
echo "[lab] ${BRANCH_ID}: eth0=${CLIENT_IP} aliases=${DEVICE_IPS:-none} default via ${CLIENT_GW}"

if [ "${RUN_GENERATOR:-0}" = "1" ]; then
  mkdir -p /var/log
  BRANCH_ID="$BRANCH_ID" API_URL="${API_URL:-http://10.250.0.1:8000}" \
    RATE="${RATE:-1.0}" FLEET_MODE="${FLEET_MODE:-1}" \
    nohup /opt/lab/run_branch_client.sh >> /var/log/generator.log 2>&1 &
  echo "[lab] generator started (log: /var/log/generator.log, metrics :9105, control :9106)"
else
  echo "[lab] generator NOT started. Run: BRANCH_ID=${BRANCH_ID} /opt/lab/run_branch_client.sh"
fi
exec /bin/sh
