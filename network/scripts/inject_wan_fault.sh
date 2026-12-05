#!/usr/bin/env sh
# Controlled fault-injection helper for Linux/FRR GNS3 router interfaces.
# Examples:
#   ./inject_wan_fault.sh down eth0
#   ./inject_wan_fault.sh delay eth0 350ms
#   ./inject_wan_fault.sh loss eth0 25%
#   ./inject_wan_fault.sh restore eth0

set -eu

ACTION="${1:?Action required: down | delay | loss | restore}"
IFACE="${2:?Interface required (e.g. eth0)}"
PARAM="${3:-}"

case "${ACTION}" in
  down)
    ip link set dev "${IFACE}" down
    ;;
  delay)
    tc qdisc replace dev "${IFACE}" root netem delay "${PARAM:-300ms}"
    ;;
  loss)
    tc qdisc replace dev "${IFACE}" root netem loss "${PARAM:-25%}"
    ;;
  restore)
    ip link set dev "${IFACE}" up
    tc qdisc del dev "${IFACE}" root 2>/dev/null || true
    ;;
  *)
    echo "Unsupported action: ${ACTION}" >&2
    exit 1
    ;;
esac
