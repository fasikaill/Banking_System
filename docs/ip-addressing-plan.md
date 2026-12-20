# Fictional Lab IP Addressing Plan (5-Branch Expansion)

> **Educational Lab Only:** All IP addresses below are private RFC 1918 lab ranges chosen to avoid collisions with typical home Wi-Fi (`192.168.0.0/16`), Docker bridge (`172.17.0.0/16`), and WSL2 ranges (`172.16.0.0/12`). Never use a real bank's internal IP plan.

## 1. Subnets & Router Summary

| Segment / Link | Subnet | Gateway / Endpoints | Purpose |
|---|---|---|---|
| Host-to-GNS3 Cloud Lab Link | `10.250.0.0/24` | Host Lab Adapter: `10.250.0.1`, `DC-R1`: `10.250.0.2` | Bridges GNS3 `DC-R1` to Docker-hosted API (`10.250.0.1:8000`) & exporters |
| Core WAN: `DC-R1` <-> `WAN-R1` | `10.251.0.0/30` | `DC-R1`: `10.251.0.1`, `WAN-R1`: `10.251.0.2` | Data center to WAN core |
| Core: `HO-R1` <-> `WAN-R1` | `10.251.0.4/30` | `HO-R1`: `10.251.0.5`, `WAN-R1`: `10.251.0.6` | Head office to WAN core |
| WAN Link: `WAN-R1` <-> `BR-1` | `10.251.1.0/30` | `WAN-R1`: `10.251.1.1`, `BR-1`: `10.251.1.2` | Branch 1 WAN link (default delay assumption: 10 ms) |
| WAN Link: `WAN-R1` <-> `BR-2` | `10.251.1.4/30` | `WAN-R1`: `10.251.1.5`, `BR-2`: `10.251.1.6` | Branch 2 WAN link (25 ms) |
| WAN Link: `WAN-R1` <-> `BR-3` | `10.251.1.8/30` | `WAN-R1`: `10.251.1.9`, `BR-3`: `10.251.1.10` | Branch 3 WAN link (40 ms) |
| WAN Link: `WAN-R1` <-> `BR-4` | `10.251.1.12/30` | `WAN-R1`: `10.251.1.13`, `BR-4`: `10.251.1.14` | Branch 4 WAN link (55 ms) |
| WAN Link: `WAN-R1` <-> `BR-5` | `10.251.1.16/30` | `WAN-R1`: `10.251.1.17`, `BR-5`: `10.251.1.18` | Branch 5 WAN link (70 ms) |
| Branch 1 LAN (`BR-01`) | `10.252.1.0/24` | `BR-1`: `10.252.1.1` via `BR1-SW` -> `BR1-Client` `10.252.1.10` | 3 tellers (`.11-.13`) + 2 ATMs (`.21-.22`) |
| Branch 2 LAN (`BR-02`) | `10.252.2.0/24` | `BR-2`: `10.252.2.1` via `BR2-SW` -> `BR2-Client` `10.252.2.10` | 3 tellers (`.11-.13`) + 2 ATMs (`.21-.22`) |
| Branch 3 LAN (`BR-03`) | `10.252.3.0/24` | `BR-3`: `10.252.3.1` via `BR3-SW` -> `BR3-Client` `10.252.3.10` | 3 tellers (`.11-.13`) + 2 ATMs (`.21-.22`) |
| Branch 4 LAN (`BR-04`) | `10.252.4.0/24` | `BR-4`: `10.252.4.1` via `BR4-SW` -> `BR4-Client` `10.252.4.10` | 3 tellers (`.11-.13`) + 2 ATMs (`.21-.22`) |
| Branch 5 LAN (`BR-05`) | `10.252.5.0/24` | `BR-5`: `10.252.5.1` via `BR5-SW` -> `BR5-Client` `10.252.5.10` | 3 tellers (`.11-.13`) + 2 ATMs (`.21-.22`) |
| Head Office LAN (`HO-01`) | `10.252.10.0/24` | `HO-R1`: `10.252.10.1` | Head office management / admin client |
| Router Loopbacks (SNMP/Mgmt) | `10.255.0.0/24` | `DC-R1`: `10.255.0.1`, `WAN-R1`: `10.255.0.2`, `HO-R1`: `10.255.0.3`, `BR-1`: `10.255.0.11`, `BR-2`: `10.255.0.12`, `BR-3`: `10.255.0.13`, `BR-4`: `10.255.0.14`, `BR-5`: `10.255.0.15` | Stable SNMP & Blackbox ICMP targets (/32 each, advertised in OSPF) |

## 2. Simulated Branch Endpoints (15 Tellers + 10 ATMs)

Each branch uses one lightweight `bank-lab/branch-client:1.0` container attached to its branch Ethernet switch (`BR{n}-SW`). The primary IP (`10.252.{n}.10/24`) serves Prometheus metrics (`:9105`) and the branch simulator control API (`:9106`). Virtual secondary IPs on `eth0` bind each independent teller and ATM HTTP worker:

| Branch | Switch | Container | Teller 1 (`BRANCH`) | Teller 2 (`BRANCH`) | Teller 3 (`BRANCH`) | ATM 1 (`ATM`) | ATM 2 (`ATM`) |
|---|---|---|---|---|---|---|---|
| `BR-01` | `BR1-SW` | `BR1-Client` (`10.252.1.10`) | `BR-01-T1` (`10.252.1.11`) | `BR-01-T2` (`10.252.1.12`) | `BR-01-T3` (`10.252.1.13`) | `BR-01-ATM1` (`10.252.1.21`) | `BR-01-ATM2` (`10.252.1.22`) |
| `BR-02` | `BR2-SW` | `BR2-Client` (`10.252.2.10`) | `BR-02-T1` (`10.252.2.11`) | `BR-02-T2` (`10.252.2.12`) | `BR-02-T3` (`10.252.2.13`) | `BR-02-ATM1` (`10.252.2.21`) | `BR-02-ATM2` (`10.252.2.22`) |
| `BR-03` | `BR3-SW` | `BR3-Client` (`10.252.3.10`) | `BR-03-T1` (`10.252.3.11`) | `BR-03-T2` (`10.252.3.12`) | `BR-03-T3` (`10.252.3.13`) | `BR-03-ATM1` (`10.252.3.21`) | `BR-03-ATM2` (`10.252.3.22`) |
| `BR-04` | `BR4-SW` | `BR4-Client` (`10.252.4.10`) | `BR-04-T1` (`10.252.4.11`) | `BR-04-T2` (`10.252.4.12`) | `BR-04-T3` (`10.252.4.13`) | `BR-04-ATM1` (`10.252.4.21`) | `BR-04-ATM2` (`10.252.4.22`) |
| `BR-05` | `BR5-SW` | `BR5-Client` (`10.252.5.10`) | `BR-05-T1` (`10.252.5.11`) | `BR-05-T2` (`10.252.5.12`) | `BR-05-T3` (`10.252.5.13`) | `BR-05-ATM1` (`10.252.5.21`) | `BR-05-ATM2` (`10.252.5.22`) |

## 3. Host Static Return Routes (Required on Windows Host)

The `/16` supernet routes already cover `BR-4` and `BR-5` with no change needed:

```powershell
route add 10.251.0.0 mask 255.255.0.0 10.250.0.2
route add 10.252.0.0 mask 255.255.0.0 10.250.0.2
route add 10.255.0.0 mask 255.255.255.0 10.250.0.2
```

## 4. Interface-to-Adapter Map (matches `network/topology.json`)

| Router | eth0 | eth1 | eth2 | eth3 | eth4 | eth5 | eth6 |
|---|---|---|---|---|---|---|---|
| `DC-R1` | Cloud `10.250.0.2/24` | `WAN-R1` `10.251.0.1/30` | - | - | - | - | - |
| `WAN-R1` | `DC-R1` `10.251.0.2/30` | `HO-R1` `10.251.0.6/30` | `BR-1` `10.251.1.1/30` | `BR-2` `10.251.1.5/30` | `BR-3` `10.251.1.9/30` | `BR-4` `10.251.1.13/30` | `BR-5` `10.251.1.17/30` |
| `HO-R1` | `WAN-R1` `10.251.0.5/30` | HO LAN `10.252.10.1/24` | - | - | - | - | - |
| `BR-n` (`1..5`) | `WAN-R1` (`10.251.1.{2,6,10,14,18}/30`) | `BR{n}-SW:port0` (`10.252.{n}.1/24`) | - | - | - | - | - |
