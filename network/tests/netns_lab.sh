#!/usr/bin/env bash
# Linux network-namespace emulation of the GNS3 bank topology.
#
# PURPOSE: run the *real* network/router-configs/*/frr.conf files under real FRR
# daemons (zebra + ospfd) and real net-snmp, wired exactly like the GNS3 topology,
# so routing/OSPF/SNMP/addressing can be verified on any Linux machine without GNS3.
#
# THIS IS NOT GNS3. It does not prove GNS3 images, Cloud-node bridging, Docker
# Desktop routing, or Windows host routes. See docs/gns3-topology.md ("What was
# and was not verified").
#
# Requires: root, iproute2, frr (zebra, ospfd), snmpd (optional), python3.
# Usage: sudo network/tests/netns_lab.sh up | down | exec <node> <cmd...> | vtysh <router> <cmd>
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CONF_DIR="${ROOT}/network/router-configs"
RUN=/run/frr-lab
FRR_BIN=/usr/lib/frr
ROUTERS=(DC-R1 WAN-R1 HO-R1 BR-1 BR-2 BR-3)
CLIENTS=(BR1-Client BR2-Client BR3-Client)
NODES=(HOST "${ROUTERS[@]}" "${CLIENTS[@]}")
ns() { echo "lab-$1"; }
nsx() { local n="$1"; shift; ip netns exec "$(ns "$n")" "$@"; }

link() { # link <nodeA> <ifA> <nodeB> <ifB>
  local a="$1" ia="$2" b="$3" ib="$4" ta tb
  ta="t$RANDOM$RANDOM"; tb="t$RANDOM$RANDOM"
  ip link add "$ta" type veth peer name "$tb"
  ip link set "$ta" netns "$(ns "$a")" name "$ia"
  ip link set "$tb" netns "$(ns "$b")" name "$ib"
  nsx "$a" ip link set "$ia" up
  nsx "$b" ip link set "$ib" up
}

up() {
  down 2>/dev/null || true
  mkdir -p "$RUN"; chown frr:frr "$RUN" 2>/dev/null || true
  for n in "${NODES[@]}"; do ip netns add "$(ns "$n")"; nsx "$n" ip link set lo up; done
  # Routers are NOT pre-set to forward: forwarding must come from "ip forwarding" in frr.conf.
  # HOST stands in for the Docker host and is only an endpoint, so it needs no forwarding.

  # Wiring: identical to network/gns3 adapter numbering (ethN == GNS3 adapter N)
  link HOST   eth0 DC-R1  eth0
  link DC-R1  eth1 WAN-R1 eth0
  link WAN-R1 eth1 HO-R1  eth0
  link WAN-R1 eth2 BR-1   eth0
  link WAN-R1 eth3 BR-2   eth0
  link WAN-R1 eth4 BR-3   eth0
  link BR-1   eth1 BR1-Client eth0
  link BR-2   eth1 BR2-Client eth0
  link BR-3   eth1 BR3-Client eth0

  # Docker-host stand-in (documented Windows/Linux host return routes)
  nsx HOST ip addr add 10.250.0.1/24 dev eth0
  nsx HOST ip route add 10.251.0.0/16 via 10.250.0.2
  nsx HOST ip route add 10.252.0.0/16 via 10.250.0.2
  nsx HOST ip route add 10.255.0.0/24 via 10.250.0.2

  # Branch clients: static address + default gateway (what the client image does)
  for i in 1 2 3; do
    nsx "BR${i}-Client" ip addr add "10.252.${i}.10/24" dev eth0
    nsx "BR${i}-Client" ip route add default via "10.252.${i}.1"
  done

  # Start FRR (zebra + ospfd) per router with the repo's real frr.conf
  for r in "${ROUTERS[@]}"; do
    d="$RUN/$r"; mkdir -p "$d"; cp "$CONF_DIR/$r/frr.conf" "$d/frr.conf"
    chown -R frr:frr "$d"
    : > "$d/empty.conf"; chown frr:frr "$d/empty.conf"
    nsx "$r" "$FRR_BIN/zebra" -d -f "$d/empty.conf" -i "$d/zebra.pid" -z "$d/zserv.api" --vty_socket "$d" -u frr -g frr
    nsx "$r" "$FRR_BIN/ospfd" -d -f "$d/empty.conf" -i "$d/ospfd.pid" -z "$d/zserv.api" --vty_socket "$d" -u frr -g frr
  done
  sleep 2
  for r in "${ROUTERS[@]}"; do
    d="$RUN/$r"
    nsx "$r" vtysh --vty_socket "$d" -f "$d/frr.conf" >"$d/apply.log" 2>&1 || { echo "config apply FAILED on $r"; cat "$d/apply.log"; }
  done
  # net-snmp with the repo's real snmpd.conf (skipped if snmpd is not installed)
  if command -v snmpd >/dev/null 2>&1; then
    for r in "${ROUTERS[@]}"; do
      d="$RUN/$r"
      nsx "$r" snmpd -C -c "$ROOT/network/router-configs/common/snmpd.conf" -p "$d/snmpd.pid" -Lf "$d/snmpd.log" -I -ifTable_ioctl 2>/dev/null \
        || nsx "$r" snmpd -C -c "$ROOT/network/router-configs/common/snmpd.conf" -p "$d/snmpd.pid" -Lf "$d/snmpd.log"
    done
  fi
  echo "lab up"
}

down() {
  for r in "${ROUTERS[@]}"; do
    for f in "$RUN/$r"/*.pid "$RUN/$r"/snmpd.pid; do
      [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null || true
    done
  done
  pkill -f "http.server 8000 --bind 10.250.0.1" 2>/dev/null || true
  sleep 1
  for n in "${NODES[@]}"; do ip netns del "$(ns "$n")" 2>/dev/null || true; done
  rm -rf "$RUN"
}

case "${1:-}" in
  up) up ;;
  down) down ;;
  exec) shift; n="$1"; shift; nsx "$n" "$@" ;;
  vtysh) shift; r="$1"; shift; nsx "$r" vtysh --vty_socket "$RUN/$r" -c "$*" ;;
  *) echo "usage: $0 up|down|exec <node> <cmd...>|vtysh <router> <cmd>"; exit 2 ;;
esac
