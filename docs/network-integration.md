# GNS3-to-Docker Connectivity Test Plan (Phase 0 Draft)

> **Status:** Draft (Phase 0). Actual host/VM adapters, IP ranges, and firewall rules must be verified and updated in Phase 4 once Docker Desktop/Engine and GNS3 are installed on the lab workstation.

## 1. Objective

Prove bidirectional IP reachability between simulated GNS3 branch/client nodes and the Docker Compose banking API (and later Prometheus exporters) without bypassing the simulated GNS3 WAN path and without exposing services on public interfaces.

## 2. Host Environment Constraints Observed (Phase 0)

- **Host OS:** Windows 11 Home (10.0.26300)
- **RAM / CPU:** ~7.65 GB RAM, 4 logical processors
- **Docker / WSL2 / GNS3:** Not yet installed on this workstation.

Because Docker Desktop on Windows (WSL2 backend) and GNS3 (local Windows server or GNS3 VM in VMware/VirtualBox) reside on separate virtual network adapters, automatic routing cannot be assumed.

## 3. Planned Lab Interface Pattern

1. **Dedicated Lab Adapter:** Use a host-only / Microsoft KM-TEST Loopback or VMware/VirtualBox host-only adapter on the Windows host (for example, `10.250.0.1/24`, non-overlapping with home Wi-Fi, Docker bridge `172.17.0.0/16`, and WSL2 `172.16.0.0/12`).
2. **Docker API Binding:** Bind the Compose `api` port (`API_PORT=8000`) to `API_BIND_HOST=<lab-adapter-ip>` (instead of `127.0.0.1`) when testing with GNS3, and restrict port `8000` with Windows Defender Firewall rules so only the GNS3 lab subnet can reach it.
3. **GNS3 Cloud Node:** Connect `DC-R1` (data-center router) to a GNS3 Cloud node bridged to the same host lab adapter.
4. **Static/Dynamic Return Route:** Ensure `DC-R1` and the Windows host have return routes to the fictional branch subnets (`BR-01`, `BR-02`, `BR-03`) via the GNS3 Cloud link so traffic from branch clients enters `DC-R1` and reaches the API without NAT masking branch source IPs (unless documented).

## 4. Verification Steps (To Run in Phase 4)

1. Confirm Docker Compose `api` listens on `<lab-adapter-ip>:8000` and `/health/live` responds from the host.
2. Ping `<lab-adapter-ip>` from `DC-R1` inside GNS3.
3. `curl http://<lab-adapter-ip>:8000/health/ready` from a branch client (`BR-1` client) inside GNS3.
4. Disconnect `BR-1` WAN link and verify `BR-1` fails while `BR-2` and `BR-3` continue reaching `/health/ready`.
5. Record the final verified IP plan in `docs/ip-addressing-plan.md` and update this file.
