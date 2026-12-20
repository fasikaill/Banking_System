# Router and OSPF Configuration (5-Branch Expansion)

Files: `network/router-configs/<ROUTER>/frr.conf` (one per router across `DC-R1`, `WAN-R1`, `HO-R1`, `BR-1..BR-5`) and `network/router-configs/common/snmpd.conf` (shared). The router image copies the file named by `ROUTER_NAME` to `/etc/frr/frr.conf`, enables `zebra` and `ospfd`, starts `snmpd`, then FRR.
`python network/tests/check_configs.py` verifies every line described here against `network/topology.json`.

## 1. OSPF Design

| Item | Choice | Why |
|---|---|---|
| Areas | Single area `0.0.0.0` | Eight routers; single area keeps convergence fast and simple |
| Router IDs | Loopback address of each router | Stable, unique (`10.255.0.1`–`.3`, `.11`–`.15`) |
| Link type | `point-to-point` on every router-to-router `/30` | Avoids unnecessary DR/BDR election delay on `/30` links |
| Timers | Hello `2 s`, Dead `6 s`, **symmetric on both ends** | Bounds routing detection to a few seconds so Prometheus dominates MTTD |
| Passive interfaces | Every LAN/host-facing interface (`BR-1..5 eth1`, `HO-R1 eth1`, `DC-R1 eth0`) | Subnets advertised without sending OSPF hellos toward clients or host |
| Advertised prefixes | All `/30` links, branch LANs `10.252.{1..5}.0/24`, host link `10.250.0.0/24`, all loopbacks | Full bidirectional reachability |
| Default route | `DC-R1` originates `0.0.0.0/0` (`always`) | Convenience default; lab routes are explicitly advertised |

## 2. Expected OSPF Neighbors (5-Branch Lab)

- `WAN-R1`: **7** `Full/-` neighbors (`DC-R1` `10.255.0.1`, `HO-R1` `10.255.0.3`, `BR-1..BR-5` `10.255.0.11..15`).
- `DC-R1`, `HO-R1`, `BR-1..BR-5`: **1** `Full/-` neighbor each (`WAN-R1` `10.255.0.2`).

Quick router inspection commands:
```bash
vtysh -c "show ip ospf neighbor"
vtysh -c "show ip route"
vtysh -c "show ip ospf interface eth0"
```

## 3. SNMP

`snmpd.conf` permits read-only SNMPv2c (`lab_snmp_readonly`) from `10.250.0.0/24` and `127.0.0.1` on UDP `161`, matching `monitoring/snmp-exporter/snmp.yml` (`lab_v2c`, module `system_and_if`). Exposed metrics include `sysUpTime`, `ifOperStatus`, `ifInOctets`, `ifOutOctets`, `ifInErrors`, `ifOutErrors`, `ifInDiscards`, and `ifOutDiscards`. SNMPv2c is cleartext and restricted strictly to this isolated educational lab.

## 4. Measured Effect of OSPF Tuning (Linux Namespace Emulation)

| Configuration | OSPF detects failure | Adjacency/route restored | Runs |
|---|---|---|---|
| Original: broadcast, hello 10 s / dead 40 s | 39.5 s | 19.8 s | 1 |
| Current: point-to-point, hello 2 s / dead 6 s | 4.3 / 5.8 / 5.9 s | 12.0 / 12.1 / 12.0 s | 3 (`docs/test-results/netns-verification.md`) |
