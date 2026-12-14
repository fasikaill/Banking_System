# Router and OSPF Configuration

Files: `network/router-configs/<ROUTER>/frr.conf` (one per router) and
`network/router-configs/common/snmpd.conf` (shared). The router image copies the file named by
`ROUTER_NAME` to `/etc/frr/frr.conf`, enables `zebra` and `ospfd`, starts `snmpd`, then FRR.
`python3 network/tests/check_configs.py` verifies every line described here against `network/topology.json`.

## 1. Anatomy of a configuration (DC-R1)

```
frr defaults traditional
hostname DC-R1
log syslog informational
ip forwarding                      # zebra enables IPv4 forwarding; no external sysctl needed
interface lo
 ip address 10.255.0.1/32          # stable router identity; SNMP and ICMP-probe target
interface eth0                     # GNS3 adapter 0 -> Cloud node -> Docker host
 ip address 10.250.0.2/24
interface eth1                     # GNS3 adapter 1 -> WAN-R1
 ip address 10.251.0.1/30
 ip ospf network point-to-point
 ip ospf hello-interval 2
 ip ospf dead-interval 6
router ospf
 ospf router-id 10.255.0.1         # equals the loopback, unique per router
 passive-interface eth0            # advertise the host link, never form adjacencies on it
 network 10.250.0.0/24 area 0.0.0.0
 network 10.251.0.0/30 area 0.0.0.0
 network 10.255.0.1/32 area 0.0.0.0
 default-information originate always
```

## 2. OSPF design

| Item | Choice | Why |
|---|---|---|
| Areas | Single area 0.0.0.0 | Six routers; multi-area adds nothing for a lab of this size |
| Router IDs | Loopback address of each router | Stable, unique, readable (`10.255.0.x`) |
| Link type | `point-to-point` on every router-to-router /30 | Linux Ethernet defaults to *broadcast*, which runs a DR/BDR election and waits a full dead interval first. Not needed on two-node links |
| Timers | hello 2 s, dead 6 s, **identical on both ends** | Bounds failure detection to a few seconds so measured detection time is dominated by Prometheus (scrape interval + alert `for:`), not OSPF. Mismatched timers prevent adjacency; the static checker enforces symmetry |
| Passive interfaces | Every LAN/host-facing interface (branch LANs, HO LAN, DC `eth0`) | Subnets are advertised, no OSPF traffic is sent toward clients or the host |
| Advertised prefixes | Connected /30 links, LANs, host link `10.250.0.0/24`, all loopbacks | Gives every router a route to every other segment; return traffic works because every router, not only the edge, knows the client subnets |
| Default route | `DC-R1` originates `0.0.0.0/0` (`always`) | Convenience; **no monitored path depends on it** (all lab prefixes are advertised explicitly). It can be removed without effect on the tests in this repo |
| HO LAN | Configured and passive, no node attached | With no carrier the interface is down and the prefix is not advertised (observed) |

Return routes on the Docker host are static (see `gns3-topology.md`); the host does not run OSPF.

## 3. Path and expected routing

A branch client (`10.252.n.10`) sends to its gateway `10.252.n.1`. The branch router learns
`10.250.0.0/24` from OSPF via WAN-R1 and DC-R1 and forwards there; DC-R1 delivers to `10.250.0.1:8000`.
Replies follow the host's static route `10.252.0.0/16 via 10.250.0.2` back through DC-R1 and WAN-R1.
Expected OSPF neighbours: DC-R1 1 (WAN-R1), WAN-R1 5, HO-R1 1, each BR-n 1.

Commands on a router console: `vtysh -c "show ip ospf neighbor"`, `show ip route`, `show ip ospf database`,
`show ip ospf interface eth0`.

## 4. SNMP

`snmpd.conf` allows read-only SNMPv2c with community `lab_snmp_readonly` from `10.250.0.0/24` and
`127.0.0.1`, listening on UDP 161. It matches `monitoring/snmp-exporter/snmp.yml` (`lab_v2c`) and the
checker fails if they drift. SNMPv2c with a shared community is cleartext and acceptable only on this isolated
lab; do not reuse it elsewhere. Quick test from the host:
`snmpget -v2c -c lab_snmp_readonly 10.255.0.11 1.3.6.1.2.1.1.3.0`.

## 5. Measured effect of the OSPF changes (namespace emulation, silent link failure)

| Configuration | OSPF notices failure | Adjacency/route back after repair | Runs |
|---|---|---|---|
| Original: broadcast, hello 10 s / dead 40 s | 39.5 s | 19.8 s | 1 |
| Current: point-to-point, hello 2 s / dead 6 s | 4.3 / 5.8 / 5.9 s | 12.0 / 12.1 / 12.0 s | 3 (see `docs/test-results/netns-verification.md`) |

An earlier ad-hoc run of the current configuration saw recovery between 7 and 12 s, so treat recovery as
"about 7-12 s". These are emulation numbers; GNS3 results will differ and must be measured there.
The original-configuration figure is a single run and is indicative only.
