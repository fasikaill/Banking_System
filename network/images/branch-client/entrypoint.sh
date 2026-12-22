#!/bin/sh
# Configure the client NIC with primary management IP plus virtual teller/ATM IPs,
# ALWAYS start the fleet control server (:9106) and Prometheus metrics server (:9105)
# so the Experiment Control Panel and Prometheus can reach every branch immediately.
# Traffic starts PAUSED by default (START_PAUSED=1) unless RUN_GENERATOR=1 or START_PAUSED=0.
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

# Derive default paused state: paused unless explicitly autostarted.
if [ -z "${START_PAUSED:-}" ]; then
  if [ "${RUN_GENERATOR:-0}" = "1" ]; then
    START_PAUSED=0
  else
    START_PAUSED=1
  fi
fi

mkdir -p /var/log
if ! pgrep -f "generator.fleet_cli" >/dev/null 2>&1; then
  EXTRA_ARGS=""
  if [ "$START_PAUSED" = "1" ]; then
    EXTRA_ARGS="--start-paused"
  else
    EXTRA_ARGS="--start-active"
  fi
  BRANCH_ID="$BRANCH_ID" API_URL="${API_URL:-http://10.250.0.1:8000}" \
    RATE="${RATE:-0.2}" FLEET_MODE="${FLEET_MODE:-1}" \
    nohup /opt/lab/run_branch_client.sh $EXTRA_ARGS >> /var/log/generator.log 2>&1 &
  echo "[lab] ${BRANCH_ID}: fleet service started (metrics :9105, control :9106, paused=${START_PAUSED}, log=/var/log/generator.log)"
else
  echo "[lab] ${BRANCH_ID}: fleet service already running"
fi
exec /bin/sh
