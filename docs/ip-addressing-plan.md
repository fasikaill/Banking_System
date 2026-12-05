# Fictional Lab IP Addressing Plan (Phase 4)

> **Educational Lab Only:** All IP addresses below are private RFC 1918 lab ranges chosen to avoid collisions with typical home Wi-Fi (`192.168.0.0/16`), Docker bridge (`172.17.0.0/16`), and WSL2 ranges (`172.16.0.0/12`). Never use a real bank's internal IP plan.

## 1. Subnets Summary

| Segment / Link | Subnet | Gateway / Endpoints | Purpose |
|---|---|---|---|
| Host-to-GNS3 Cloud Lab Link | `10.250.0.0/24` | Host Lab Adapter: `10.250.0.1`, `DC-R1`: `10.250.0.2` | Bridges GNS3 `DC-R1` to Docker-hosted API (`10.250.0.1:8000`) & exporters |
| Core WAN: `DC-R1` <-> `WAN-R1` | `10.251.0.0/30` | `DC-R1`: `10.251.0.1`, `WAN-R1`: `10.251.0.2` | Data center to WAN core |
| Core: `HO-R1` <-> `WAN-R1` | `10.251.0.4/30` | `HO-R1`: `10.251.0.5`, `WAN-R1`: `10.251.0.6` | Head office to WAN core |
| WAN Link: `WAN-R1` <-> `BR-1` | `10.251.1.0/30` | `WAN-R1`: `10.251.1.1`, `BR-1`: `10.251.1.2` | Branch 1 WAN link (fault injection target) |
| WAN Link: `WAN-R1` <-> `BR-2` | `10.251.1.4/30` | `WAN-R1`: `10.251.1.5`, `BR-2`: `10.251.1.6` | Branch 2 WAN link |
| WAN Link: `WAN-R1` <-> `BR-3` | `10.251.1.8/30` | `WAN-R1`: `10.251.1.9`, `BR-3`: `10.251.1.10` | Branch 3 WAN link |
| Branch 1 LAN (`BR-01`) | `10.252.1.0/24` | `BR-1`: `10.252.1.1`, Client: `10.252.1.10` | `BR-01` client traffic & probe target |
| Branch 2 LAN (`BR-02`) | `10.252.2.0/24` | `BR-2`: `10.252.2.1`, Client: `10.252.2.10` | `BR-02` client traffic & probe target |
| Branch 3 LAN (`BR-03`) | `10.252.3.0/24` | `BR-3`: `10.252.3.1`, Client: `10.252.3.10` | `BR-03` client traffic & probe target |
| Head Office LAN (`HO-01`) | `10.252.10.0/24` | `HO-R1`: `10.252.10.1` | Head office management / admin client |
| Router Loopbacks (SNMP/Mgmt) | `10.255.0.0/24` | `DC-R1`: `.1`, `WAN-R1`: `.2`, `HO-R1`: `.3`, `BR-1`: `.11`, `BR-2`: `.12`, `BR-3`: `.13` | Stable SNMP & Blackbox ICMP targets |

## 2. Host Static Return Routes (Required on Windows Host)

When `DC-R1` (`10.250.0.2`) connects to the Windows host lab adapter (`10.250.0.1`), add return routes on the host so Docker exporters (`snmp-exporter`, `blackbox-exporter`) and API responses route back into GNS3:

```powershell
route add 10.251.0.0 mask 255.255.0.0 10.250.0.2
route add 10.252.0.0 mask 255.255.0.0 10.250.0.2
route add 10.255.0.0 mask 255.255.255.0 10.250.0.2
```
