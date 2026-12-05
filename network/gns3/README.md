# GNS3 Topology & Lab Setup Guide (Phase 4)

> **Verification Status:** GNS3 is not installed on the authoring workstation, so these router/client configs are declarative templates ready to import and test once GNS3 (with FRRouting + Net-SNMP Alpine/Linux nodes) and Docker Desktop are available.

## Logical Topology

```text
  [BR-1 Client 10.252.1.10] --- [BR-1] ---\
  [BR-2 Client 10.252.2.10] --- [BR-2] ----+--- [WAN-R1] --- [DC-R1] --- [GNS3 Cloud: 10.250.0.1]
  [BR-3 Client 10.252.3.10] --- [BR-3] ---/        |                           |
                                                [HO-R1]                 Docker Compose API (:8000)
```

## Setup Checklist on Lab Workstation

1. Enable WSL2 and start Docker Desktop; verify `docker compose up --build -d --wait`.
2. Import `network/gns3/banking-observability-lab.gns3` into GNS3 (or create the 6 FRR Linux router nodes `DC-R1`, `WAN-R1`, `HO-R1`, `BR-1`, `BR-2`, `BR-3`, 3 branch clients, and Cloud node).
3. Configure a host-only / Microsoft KM-TEST Loopback adapter with `10.250.0.1/24` and bind the `Docker-Host-Cloud` node to it.
4. Update `.env`: set `API_BIND_HOST=10.250.0.1` and allow inbound TCP `8000` only from `10.252.0.0/16` in Windows Defender Firewall.
5. Apply interface/OSPF configs from `network/router-configs/<node>/frr.conf` and `network/router-configs/common/snmpd.conf`.
6. Add host static routes from `docs/ip-addressing-plan.md` pointing `10.251.0.0/16`, `10.252.0.0/16`, and `10.255.0.0/24` via `10.250.0.2`.
7. Start the GNS3-integrated Docker monitoring stack:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.gns3.yml up -d
   ```
8. Run `network/client-configs/run_branch_client.sh` on each branch client node pointing at `http://10.250.0.1:8000`.
9. Verify branch isolation: disable `BR-1` WAN interface (`network/scripts/inject_wan_fault.sh down eth0`) and confirm `BR-01` traffic fails while `BR-02` and `BR-03` continue succeeding.
