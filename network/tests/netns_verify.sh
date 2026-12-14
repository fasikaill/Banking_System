#!/usr/bin/env bash
# Acceptance checks for the topology stage, run on the Linux network-namespace
# emulation (network/tests/netns_lab.sh). Writes an evidence report containing ONLY
# what this run observed.
#
# THIS IS NOT A GNS3 TEST. It proves the router configs (real frr.conf, real FRR,
# real net-snmp) behave correctly when wired as in network/topology.json. It does
# not prove the Docker images, GNS3 itself, Cloud-node bridging, or Windows/Docker
# Desktop routing. Those need the manual steps in docs/gns3-topology.md.
#
# Usage: sudo network/tests/netns_verify.sh [report.md]   (about 2-3 minutes)
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LAB="$ROOT/network/tests/netns_lab.sh"
REPORT="${1:-$ROOT/docs/test-results/netns-verification.md}"
RUNS="${FAULT_RUNS:-3}"
SNMP_COMMUNITY="$(python3 -c "import json;print(json.load(open('$ROOT/network/topology.json'))['snmp']['community'])")"
ROUTERS=(DC-R1 WAN-R1 HO-R1 BR-1 BR-2 BR-3)
declare -A LOOP=([DC-R1]=10.255.0.1 [WAN-R1]=10.255.0.2 [HO-R1]=10.255.0.3 [BR-1]=10.255.0.11 [BR-2]=10.255.0.12 [BR-3]=10.255.0.13)
declare -A NEIGH=([DC-R1]=1 [WAN-R1]=5 [HO-R1]=1 [BR-1]=1 [BR-2]=1 [BR-3]=1)
PREFIXES=(10.250.0.0/24 10.251.0.0/30 10.251.0.4/30 10.251.1.0/30 10.251.1.4/30 10.251.1.8/30
          10.252.1.0/24 10.252.2.0/24 10.252.3.0/24
          10.255.0.1/32 10.255.0.2/32 10.255.0.3/32 10.255.0.11/32 10.255.0.12/32 10.255.0.13/32)

PASS=0; FAIL=0; LINES=()
now() { date +%s.%N; }
elapsed() { echo "$(now) $1" | awk '{printf "%.1f", $1-$2}'; }
nsx() { local n="$1"; shift; ip netns exec "lab-$n" "$@"; }
rec() { # rec <PASS|FAIL> <text>
  if [ "$1" = PASS ]; then PASS=$((PASS+1)); else FAIL=$((FAIL+1)); fi
  LINES+=("| $1 | $2 |"); echo "$1 $2"
}
assert() { if eval "$2"; then rec PASS "$1"; else rec FAIL "$1"; fi; }

drop_on()  { nsx "$1" nft -f - <<NFT
table inet fault {
  chain i { type filter hook input priority -100; iifname "$2" drop; }
  chain o { type filter hook output priority -100; oifname "$2" drop; }
}
NFT
}
drop_off() { nsx "$1" nft delete table inet fault 2>/dev/null; }

[ "$(id -u)" = 0 ] || { echo "run as root"; exit 2; }
mkdir -p "$(dirname "$REPORT")"

echo "== bringing lab up"
T0=$(now)
"$LAB" up >/dev/null 2>&1 || { echo "lab failed to start"; exit 2; }

# ---- 1. convergence: all neighbours Full and all prefixes present -------------
converged() {
  for r in "${ROUTERS[@]}"; do
    n=$("$LAB" vtysh "$r" "show ip ospf neighbor" 2>/dev/null | grep -c "Full/")
    [ "$n" -eq "${NEIGH[$r]}" ] || return 1
  done
  for r in "${ROUTERS[@]}"; do
    for p in "${PREFIXES[@]}"; do
      host="${p%/*}"
      nsx "$r" ip route show exact "$p" 2>/dev/null | grep -q . && continue
      nsx "$r" ip -4 addr show 2>/dev/null | grep -q "inet $host/" && continue
      return 1
    done
  done
  return 0
}
CONV=""
for _ in $(seq 1 90); do converged && { CONV=$(elapsed "$T0"); break; }; sleep 1; done
assert "OSPF converged: every router has all expected neighbours Full and all 15 prefixes (took ${CONV:-NA} s from lab start, includes daemon start-up)" '[ -n "$CONV" ]'

for r in "${ROUTERS[@]}"; do
  n=$("$LAB" vtysh "$r" "show ip ospf neighbor" 2>/dev/null | grep -c "Full/")
  assert "$r has ${NEIGH[$r]} OSPF neighbour(s) in Full state (found $n)" '[ "$n" -eq "${NEIGH[$r]}" ]'
  assert "$r IPv4 forwarding enabled (set by zebra from frr.conf)" '[ "$(nsx "$r" sysctl -n net.ipv4.ip_forward)" = 1 ]'
done

# ---- 2. end-to-end connectivity ----------------------------------------------
setsid -f ip netns exec lab-HOST python3 -m http.server 8000 --bind 10.250.0.1 --directory /tmp </dev/null >/dev/null 2>&1
sleep 1
for i in 1 2 3; do
  code=$(nsx "BR${i}-Client" curl -s -o /dev/null -w "%{http_code}" --max-time 5 http://10.250.0.1:8000/)
  assert "BR${i}-Client -> API stand-in 10.250.0.1:8000 returns HTTP 200 (got $code)" '[ "$code" = 200 ]'
  assert "Return path: HOST -> BR${i}-Client 10.252.${i}.10 answers ping" 'nsx HOST ping -c2 -W1 10.252.'$i'.10 >/dev/null'
done
assert "Cross-branch: BR1-Client -> BR3-Client answers ping" 'nsx BR1-Client ping -c2 -W1 10.252.3.10 >/dev/null'
for r in "${ROUTERS[@]}"; do
  assert "HOST -> $r loopback ${LOOP[$r]} answers ping (Blackbox-style target)" 'nsx HOST ping -c2 -W1 ${LOOP[$r]} >/dev/null'
done

# ---- 3. SNMP ------------------------------------------------------------------
if command -v snmpget >/dev/null 2>&1; then
  for r in "${ROUTERS[@]}"; do
    assert "SNMP sysUpTime from HOST -> $r (${LOOP[$r]}) with the lab community" \
      'nsx HOST snmpget -v2c -c "$SNMP_COMMUNITY" -t2 -r1 -Ov ${LOOP[$r]} 1.3.6.1.2.1.1.3.0 >/dev/null 2>&1'
  done
  assert "SNMP from a disallowed source (BR1-Client) is rejected" '! nsx BR1-Client snmpget -v2c -c "$SNMP_COMMUNITY" -t1 -r1 10.255.0.11 1.3.6.1.2.1.1.3.0 >/dev/null 2>&1'
else
  rec FAIL "SNMP checks skipped: snmpget not installed"
fi

# ---- 4. silent WAN failure on BR-1 (carrier stays up, like a GNS3 link suspend) -
# Every metric is timed from the SAME injection (or removal) instant, in one polling loop.
DET=(); REC=(); PDET=(); PREC=()
route_present() { nsx WAN-R1 ip route show exact 10.255.0.11/32 | grep -q .; }
ping_ok() { timeout 0.4 ip netns exec lab-HOST ping -c1 -W1 10.255.0.11 >/dev/null 2>&1; }
poll_events() { # poll_events <fail|restore> <t0>  -> sets EV_PING and EV_ROUTE (seconds since t0 or NA)
  local mode="$1" t0="$2" el
  EV_PING=NA; EV_ROUTE=NA
  while :; do
    el=$(elapsed "$t0")
    if [ "$EV_ROUTE" = NA ]; then
      if [ "$mode" = fail ]; then route_present || EV_ROUTE=$el; else route_present && EV_ROUTE=$el; fi
    fi
    if [ "$EV_PING" = NA ]; then
      if [ "$mode" = fail ]; then ping_ok || EV_PING=$(elapsed "$t0"); else ping_ok && EV_PING=$(elapsed "$t0"); fi
    fi
    [ "$EV_ROUTE" != NA ] && [ "$EV_PING" != NA ] && return 0
    [ "$(echo "$el > 40" | bc)" = 1 ] && return 1
    sleep 0.1
  done
}
for run in $(seq 1 "$RUNS"); do
  sleep 10
  route_present && ping_ok || { rec FAIL "fault run $run precondition (route and ping healthy) not met"; continue; }
  drop_on WAN-R1 eth2; drop_on BR-1 eth0; t=$(now)
  poll_events fail "$t"; pd=$EV_PING; d=$EV_ROUTE
  drop_off WAN-R1; drop_off BR-1; t=$(now)
  poll_events restore "$t"; pr=$EV_PING; r=$EV_ROUTE
  PDET+=("$pd"); DET+=("$d"); PREC+=("$pr"); REC+=("$r")
  assert "fault run $run: ICMP failure seen ${pd}s after injection; OSPF route withdrawn ${d}s; after removal ICMP recovered ${pr}s, route restored ${r}s" \
    '[ "$d" != NA ] && [ "$r" != NA ] && [ "$pd" != NA ] && [ "$pr" != NA ]'
done

"$LAB" down >/dev/null 2>&1

# ---- report -------------------------------------------------------------------
{
  echo "# Namespace-emulation verification (NOT a GNS3 result)"
  echo
  echo "Generated by \`network/tests/netns_verify.sh\` on $(date -u +%Y-%m-%dT%H:%M:%SZ)."
  echo "Host: $(uname -sr). FRR: $(/usr/lib/frr/zebra --version 2>/dev/null | head -1 || echo unknown)."
  echo
  echo "**Scope.** The real \`network/router-configs/*/frr.conf\` files ran under real FRR (zebra + ospfd) and"
  echo "real net-snmp in Linux network namespaces wired exactly as in \`network/topology.json\`. The Docker host is"
  echo "a namespace running \`python -m http.server\` on 10.250.0.1:8000 (a stand-in, **not** the FastAPI app)."
  echo "Nothing here exercises GNS3, the Docker images, the Cloud node, Docker Desktop or Windows routing."
  echo
  echo "**Result: $PASS passed, $FAIL failed.**"
  echo
  echo "| Result | Check |"
  echo "|---|---|"
  printf '%s\n' "${LINES[@]}"
  echo
  echo "## Silent WAN failure on BR-1 ($RUNS runs; drop in both directions, carrier up)"
  echo
  echo "| Run | ICMP failure detected (s) | OSPF route withdrawn (s) | ICMP recovered (s) | OSPF route restored (s) |"
  echo "|---|---|---|---|---|"
  for i in "${!DET[@]}"; do echo "| $((i+1)) | ${PDET[$i]} | ${DET[$i]} | ${PREC[$i]} | ${REC[$i]} |"; done
  echo
  echo "All four times in a row are measured from the same instant (fault injection, or fault removal for the recovery columns) by polling every ~0.1 s; each ICMP probe is cut off after 0.4 s, so expect roughly +/-0.5 s of measurement error."
  echo "OSPF timers under test: hello 2 s, dead 6 s, point-to-point. \`tc netem\` delay/loss were NOT tested (kernel lacks sch_netem in the authoring sandbox)."
} > "$REPORT"

echo; echo "RESULT: $PASS passed, $FAIL failed. Report: $REPORT"
[ "$FAIL" -eq 0 ]
