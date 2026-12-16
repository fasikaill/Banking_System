#!/bin/sh
# Start FRR (zebra + ospfd) and Net-SNMP for the router named in $ROUTER_NAME,
# then leave an interactive shell on the GNS3 console (use `vtysh` from it).
set -eu

: "${ROUTER_NAME:?ROUTER_NAME must be set, e.g. BR-1}"
SRC="/opt/lab/router-configs/${ROUTER_NAME}/frr.conf"
[ -f "$SRC" ] || { echo "No config for ROUTER_NAME=${ROUTER_NAME} (expected ${SRC})" >&2; exit 1; }

cp "$SRC" /etc/frr/frr.conf
chown frr:frr /etc/frr/frr.conf
chmod 640 /etc/frr/frr.conf
echo "service integrated-vtysh-config" > /etc/frr/vtysh.conf
chown frr:frrvty /etc/frr/vtysh.conf 2>/dev/null || true

set_daemon() { # set_daemon <name> yes|no  (idempotent)
  if grep -q "^$1=" /etc/frr/daemons; then sed -i "s/^$1=.*/$1=$2/" /etc/frr/daemons; else echo "$1=$2" >> /etc/frr/daemons; fi
}
set_daemon zebra yes
set_daemon ospfd yes
set_daemon bgpd no

# Belt and braces: frr.conf also contains "ip forwarding".
sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true

mkdir -p /var/run /var/log
snmpd -C -c /opt/lab/router-configs/common/snmpd.conf -Lf /var/log/snmpd.log -p /var/run/snmpd.pid

ulimit -n 65536 2>/dev/null || true
/usr/lib/frr/frrinit.sh start
echo "[lab] ${ROUTER_NAME}: FRR + snmpd started. Try: vtysh -c 'show ip ospf neighbor'"
exec /bin/sh
