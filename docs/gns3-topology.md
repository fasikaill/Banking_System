# GNS3 Bank Network Topology

This document describes the simulated bank network, how to rebuild it on a Windows
machine with GNS3 Desktop + VirtualBox + the GNS3 VM, how the Docker-based Banking
stack connects to it, and exactly what has and has not been verified.

Source of truth for every address, adapter and link: [`network/topology.json`](../network/topology.json).
Address rationale: [`ip-addressing-plan.md`](ip-addressing-plan.md). Router/OSPF details:
[`ospf-configuration.md`](ospf-configuration.md).

## 1. Topology

```
 BR1-Client --- BR-1 --+
 BR2-Client --- BR-2 --+--- WAN-R1 --- DC-R1 --- [Cloud node] --- host-only adapter 10.250.0.1
 BR3-Client --- BR-3 --+       |                                      |
                               +--- HO-R1                       Docker: API :8000, PostgreSQL,
                                                                Prometheus, Grafana, Loki, exporters
```

Traffic path required by the project: **branch client -> branch router -> WAN-R1 -> DC-R1 -> host (Banking API)**.

| Node | Image | Adapters (ethN = GNS3 adapter N) |
|---|---|---|
| `DC-R1`, `WAN-R1`, `HO-R1`, `BR-1`, `BR-2`, `BR-3` | `bank-lab/frr-snmp:1.0` | see [IP plan, section 3](ip-addressing-plan.md) |
| `BR1-Client`, `BR2-Client`, `BR3-Client` | `bank-lab/branch-client:1.0` | eth0 only |
| `Docker-Host-Cloud` | GNS3 Cloud node | bound to the VirtualBox host-only adapter |

Notes:
- `HO-R1` eth1 (head-office LAN `10.252.10.0/24`) is configured but intentionally has nothing attached
  (the project specifies three branch clients). With no carrier the interface stays down, so that prefix
  is **not** advertised. This was observed in the namespace test, not assumed.
- Router and client configuration is delivered by the images: the router image contains all six
  `frr.conf` files and picks one with the `ROUTER_NAME` environment variable; the client gets its
  address, gateway and branch id from environment variables. GNS3 Docker nodes cannot bind-mount host
  files, so baking configs into the image is the reproducible way.

## 2. Reproducing the lab on Windows (GNS3 Desktop + VirtualBox + GNS3 VM)

Prerequisites: Windows 10/11 with virtualization enabled, VirtualBox, GNS3 Desktop with the matching
GNS3 VM image, Docker Desktop, Python 3.10+, and OpenSSH client (built into Windows 10/11).
Memory use of nine Docker nodes plus the monitoring stack has **not** been measured; if the machine is
short on RAM, stop the traffic generator first and give the GNS3 VM only what it needs.

1. **Host-only network.** In VirtualBox create (or reuse) a host-only network and set the Windows
   adapter address to `10.250.0.1`, mask `255.255.255.0`, DHCP off. Note the adapter's exact name as
   Windows/GNS3 shows it (for example `VirtualBox Host-Only Ethernet Adapter #2`).
2. **GNS3 VM.** In GNS3 Desktop: Edit > Preferences > GNS3 VM, enable it, choose VirtualBox. The VM needs
   internet access (NAT) to pull base images while building.
3. **Build the two images inside the GNS3 VM** (Docker nodes run there):
   ```powershell
   scp -r .\Banking_System gns3@<GNS3_VM_IP>:/home/gns3/
   ssh gns3@<GNS3_VM_IP>
   ```
   ```bash
   cd Banking_System
   docker build -f network/images/frr-snmp/Dockerfile        -t bank-lab/frr-snmp:1.0 .
   docker build -f network/images/branch-client/Dockerfile   -t bank-lab/branch-client:1.0 .
   docker images | grep bank-lab
   ```
   (`<GNS3_VM_IP>` is shown on the VM console. Default VM credentials and the SSH port can differ between
   GNS3 versions; check the VM console banner.)
4. **Create the topology.** From the repository on Windows, with GNS3 Desktop running:
   ```powershell
   python network\gns3\build_topology.py --docker-compute vm --cloud-compute local `
       --cloud-interface "VirtualBox Host-Only Ethernet Adapter #2" --start
   ```
   - GNS3 3.x asks for a login (script default `admin`/`admin`; pass `--user/--password` if you changed it).
     GNS3 2.2.x uses `/v2` and needs none. The script auto-detects which one answers.
   - Add `--apply-wan-profile` for per-branch WAN delay (10/25/40 ms, **an assumption** of this repo, see section 5).
   - Add `--autostart-clients` to start traffic generation at boot; omit it to start generators by hand.
   - `python network\gns3\build_topology.py --dry-run` prints the plan without contacting GNS3.
   - If an image is missing the script stops early and names it.
5. **Host routes** (Administrator PowerShell) so replies from the Docker side can reach the lab:
   ```powershell
   route -p add 10.251.0.0 mask 255.255.0.0 10.250.0.2
   route -p add 10.252.0.0 mask 255.255.0.0 10.250.0.2
   route -p add 10.255.0.0 mask 255.255.255.0 10.250.0.2
   ```
6. **Start the Docker stack** bound to the lab adapter (never to `0.0.0.0`, so nothing is exposed publicly):
   ```powershell
   $env:API_BIND_HOST = "10.250.0.1"
   docker compose -f docker-compose.yml -f docker-compose.gns3.yml up -d
   ```
7. **Verify** (open each node's console in GNS3; allow about a minute after start):
   - Router: `vtysh -c "show ip ospf neighbor"` (all `Full`), `vtysh -c "show ip route"`.
   - `BR1-Client`: `ping -c3 10.252.1.1`, then `curl -s http://10.250.0.1:8000/health/live`.
   - Windows host: `ping 10.255.0.11` (BR-1 loopback), `ping 10.252.1.10` (client).
   - Start traffic on a client: `BRANCH_ID=BR-01 /opt/lab/run_branch_client.sh`.

## 3. Docker-to-GNS3 connectivity

| Direction | Mechanism |
|---|---|
| Branch client -> API | default gateway = branch router; OSPF carries `10.250.0.0/24` to every router; DC-R1 forwards to `10.250.0.1:8000` on the host-only adapter |
| API/host -> branch networks (replies, probes) | Windows static routes to `10.251/16`, `10.252/16`, `10.255.0/24` via DC-R1 `10.250.0.2` |
| Prometheus / Blackbox / SNMP exporter (in Docker) -> routers | container traffic leaves through the Windows host (NAT) and follows the same routes to the router loopbacks |

Known risk (unverified): the routers only answer SNMP to sources in `10.250.0.0/24`. After Docker's NAT the
exporter's source address should be the host-only adapter address `10.250.0.1`, but this depends on the
Docker Desktop backend. Test from the host first (`snmpget -v2c -c <community> 10.255.0.11 1.3.6.1.2.1.1.3.0`)
and, if polls time out while pings work, check the source address with a capture on DC-R1 eth0
(`tcpdump -ni eth0 udp port 161`).

## 4. What was verified, and what was not

| Claim | Status | Evidence |
|---|---|---|
| Router configs are internally consistent (addresses, subnets, OSPF networks, timers, SNMP, Prometheus targets, builder plan) | **Verified, automated** | `python network/tests/check_configs.py` (198 checks) |
| Real FRR 8.4.4 + net-snmp run the real `frr.conf`/`snmpd.conf`; OSPF forms; all routes present; clients reach an HTTP stand-in on the host address; return traffic, cross-branch traffic, loopback pings and SNMP work; out-of-range SNMP sources are rejected | **Verified in a Linux namespace emulation, not GNS3** | `docs/test-results/netns-verification.md` (36/36) |
| Silent WAN failure: ICMP loss visible immediately, OSPF route withdrawn in about 4-6 s, recovery about 12 s | **Measured in the emulation** (3 runs) | same report |
| `build_topology.py` payloads are accepted by a real GNS3 controller (3.0.6): project, Docker-node schema, Cloud node, link with delay filter | **Verified in parts, not as one run** | each call type succeeded against `gns3-server` 3.0.6; a full run with stand-in nodes stalled on the sandbox's Dynamips switch, so a complete 10-node build was **not** completed |
| Docker images build; routers boot in GNS3; FRR starts from `docker-start`; GNS3 consoles | **NOT verified** | no Docker/GNS3 VM available when authored |
| Cloud-node bridging, Windows routes, Docker Desktop NAT, SNMP source address | **NOT verified** | needs the Windows lab |
| `tc netem` delay/loss | **NOT verified** | kernel in the authoring sandbox lacks `sch_netem` |
| API-level behaviour over the lab (real FastAPI/PostgreSQL) | **NOT verified** | the namespace test used a plain HTTP server |

Run the automated parts yourself:

```bash
python3 -m pip install pyyaml
python3 network/tests/check_configs.py                      # no network needed
sudo apt install frr snmpd snmp iproute2 nftables bc        # Linux only
sudo network/tests/netns_verify.sh                          # about 3 minutes; writes a fresh report
```

## 5. Design decisions and deviations (please review)

- **SNMP is in-band.** The proposal describes a separate out-of-band management network so SNMP survives
  data-network faults. This repo's existing plan polls router loopbacks over the data network and that was
  kept. Consequence: during a WAN fault on a branch, SNMP counters for that branch router are unavailable
  too; ICMP and the application metrics still show the fault. Building the out-of-band network would add a
  management subnet, one adapter per node and a second host-only adapter.
- **OSPF timers were tuned** (point-to-point, hello 2 s, dead 6 s). The original broadcast defaults took
  about 40 s to notice a silent link failure in the emulation (1 run). See `ospf-configuration.md`.
- **WAN delay profile (10/25/40 ms) is an assumption.** The proposal asks for different delay/bandwidth
  per branch but no values existed. It is off unless `--apply-wan-profile` is given. Bandwidth shaping is
  not implemented (GNS3 link filters cover delay/loss, not rate).
- **Branch id travels in the request body**, not in an HTTP header as the proposal text says; this is how the
  existing generator works and was left unchanged.
