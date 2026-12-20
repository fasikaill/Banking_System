# Phase 6 Experimental Evaluation Report — Banking Network & Observability Prototype

> **Execution Environment:** All measurements below were collected live on **2026-12-16 (UTC)** against the integrated **GNS3 (`bank-network-lab`) + Docker Compose (`docker-compose.yml` + `docker-compose.gns3.yml`)** stack running on Windows (`7.65 GiB` visible RAM, `1.238 GiB` WSL2 memory limit for Docker) and the VirtualBox GNS3 VM (`192.168.56.102`, `1,962 MiB` RAM, kernel `7.0.0-43-generic`). No values are fabricated or estimated.

---

## 1. Experimental Methodology

### 1.1 System & Network Setup

- **GNS3 Topology (`bank-network-lab`):** Six FRR 9.1.0 + Net-SNMP routers (`DC-R1`, `WAN-R1`, `HO-R1`, `BR-1`, `BR-2`, `BR-3`), three Alpine Python branch clients (`BR1-Client` `10.252.1.10`, `BR2-Client` `10.252.2.10`, `BR3-Client` `10.252.3.10`), and one Windows Host-Only Cloud (`Ethernet 2`, `10.250.0.1/24`) routing via OSPF Area 0 and static return routes (`10.252.0.0/16` &rarr; `10.250.0.2`).
- **Docker Compose Services (`docker-compose.yml` + `docker-compose.gns3.yml`):** `api` (`10.250.0.1:8000`), `postgres`, `prometheus` (`monitoring/prometheus/prometheus.gns3.yml`), `grafana` (`127.0.0.1:3000`), `loki`, `alloy`, `postgres-exporter`, `blackbox-exporter`, `snmp-exporter`.
- **Continuous Baseline Traffic:** Prior to running the scenarios, continuous `traffic-generator` workers (`generator.cli`) were started inside `BR1-Client` (`SEED=20261201`), `BR2-Client` (`SEED=20261202`), and `BR3-Client` (`SEED=20261203`) at **`1.0 req/s` per branch** (`3.0 req/s` aggregate), exposing Prometheus metrics on `:9105`.
- **Sequential Single-Fault Discipline:** Only **one fault** was active at any time. Every scenario recorded a baseline snapshot, injected the fault inside a `try/finally` block guaranteeing cleanup/restoration, monitored Prometheus alerts (`/api/v1/alerts`), verified Blackbox/SNMP/transaction metrics, restored normal state, and waited for active alerts to clear before starting the next scenario.

### 1.2 Metric Definitions

- **MTTD (Mean Time to Detect):** `alert_fired_utc - fault_start_utc` — elapsed seconds from fault injection until the expected Prometheus alert entered `firing` state.
- **MTTR (Service Restoration Time):** `service_restored_utc - restore_initiated_utc` — elapsed seconds from initiating fault removal / service start until ICMP reachability recovered (`probe_success == 1.0`) or `GET http://10.250.0.1:8000/health/ready` returned HTTP `200`. Alert clearance was tracked separately (`alerts_cleared`).
- **Network Outcomes vs. Business Rejections:** Traffic-generator outcomes distinguish transport failures (`NETWORK_ERROR`, e.g., timeouts / connection refused) from deterministic business-rule rejections (`REJECTED`, e.g., HTTP `409` insufficient funds) and valid ledger commits (`COMPLETED`).

---

## 2. WAN Impairment Mechanism Verification

Before running Scenarios 1–6, both WAN impairment mechanisms present in the repository were tested on live links with `try/finally` restoration (`wan_profile_verify.json`):

1. **GNS3 API Link Filters (`PUT /v2/projects/{pid}/links/{lid}`)** applying `topology.json` `wan_link_delay_ms` (`BR-1: 10 ms`, `BR-2: 25 ms`, `BR-3: 40 ms` one-way) and packet loss (`[20]`), measured via 5-packet (`WAN-R1` &rarr; branch WAN interface) and 20-packet pings:
   - **Baseline (`filters: {}`):** `BR-1` avg `0.329 ms`, `BR-2` avg `3.079 ms`, `BR-3` avg `0.272 ms` (`0%` loss across all 3).
   - **Delay Profile Active:** `BR-1` avg `22.424 ms`, `BR-2` avg `69.825 ms`, `BR-3` avg `81.925 ms` (`0%` loss across all 3).
   - **Packet Loss Filter (`BR-1` `packet_loss: [20]`):** `20 packets transmitted, 13 received, 35% packet loss, rtt min/avg/max/mdev = 0.106/0.150/0.198/0.026 ms`.
   - **Restored (`filters: {}`):** `BR-1` avg `0.182 ms`, `BR-2` avg `0.754 ms`, `BR-3` avg `0.202 ms` (`0%` loss across all 3).
2. **`tc netem` inside FRR Router Container (`BR-1`):**
   - Verified `iproute2-6.15.0` and kernel `sch_netem` support on `BR-1 eth0`: injecting `delay 50ms` shifted `ping` RTT to `52.445 ms` avg, and `tc qdisc del dev eth0 root` immediately restored the default `fq_codel 0:` discipline.

---

## 3. Summary Comparison of the Six Experiments

| # | Scenario | Fault Mechanism | Expected Alert | Alert Fired? | MTTD (s) | MTTR (s) | Alerts Cleared? | Observed Impact Summary |
|---|---|---|---|---|---|---|---|---|
| 1 | Branch WAN Disconnection (`BR-01`) | `BR-1`: `inject_wan_fault.sh down eth0` | `BranchUnreachable` | Yes | `52.75` | `16.11` | Yes | `BR1-Client` `100%` ping loss; `BR-01` recorded `17 NETWORK_ERROR`s while `BR-02` & `BR-03` had `0` `NETWORK_ERROR`s. |
| 2 | High Network Latency (`BR-01`) | `BR-1`: `inject_wan_fault.sh delay eth0 350ms` | `HighBranchLatency` | Yes | `69.02` | `6.31` | Yes | `BR1-Client` RTT jumped to `351.08 ms` avg (`0%` loss); Blackbox RTT `354.19–376.66 ms`; `0 NETWORK_ERROR`s across all branches. |
| 3 | Packet Loss (`BR-01`) | `BR-1`: `inject_wan_fault.sh loss eth0 30%` | `SustainedPacketLoss` | Yes | `90.01` | `2.33` | Yes | `BR1-Client` `20%` ping loss (`4/5`); Blackbox registered probe timeouts (`3013.36 ms`); `BR-01` logged `2 NETWORK_ERROR`s. |
| 4 | Banking API Outage | `docker compose stop api` | `BankingAPIUnavailableOrHighErrorRate` | Yes | `57.03` | `8.83` | Yes | Simultaneous `NETWORK_ERROR` spike on all 3 branches (`BR-01: 24`, `BR-02: 25`, `BR-03: 25` over window). |
| 5 | PostgreSQL Outage | `docker compose stop postgres` | `PostgreSQLUnavailable` | Yes | `59.89` | `8.59` | Yes | `PostgreSQLUnavailable` + cascade `BankingAPIUnavailableOrHighErrorRate` fired; `10–11 NETWORK_ERROR`s/branch during fault. |
| 6 | Increased Transaction Load | Burst `15 req/s x 3` branches (`c=4`, `45 s`) | Performance / `HighTransactionFailureRate` (if `>30%` failed) | No fault alert (`0` false positives) | N/A | N/A | N/A | `1,478` burst requests (`~32.84 req/s` achieved); API `p95` `0.0818 s` &rarr; `0.2405 s`; `1,361 COMPLETED`, `1 NETWORK_ERROR` (`0.07%`). |

---

## 4. Detailed Alert Detection, Recovery & Raw Results

### 4.1 Experiment 1 — Branch WAN Disconnection (`BR-01`)

- **Timestamps (UTC):** Fault Start `2026-12-16T20:26:12.064430Z` &rarr; Alert Fired `2026-12-16T20:27:04.816006Z` (`MTTD = 52.75 s`) &rarr; Service Restored `2026-12-16T20:27:45.081742Z` (`MTTR = 16.11 s`).
- **Probe & Ping Output:**
  - Baseline Blackbox ICMP RTT: `2.31 ms` (`probe_success = 1.0`).
  - During fault Blackbox samples: `probe_success` dropped to `[0.0, 0.0, ..., 0.0]`; ICMP timeout samples `3000.13–3008.71 ms`.
  - From `BR1-Client`: `5 packets transmitted, 0 received, 100% packet loss, time 819ms`.
- **Transaction Delta (`tx_delta_full_window`):**
  - Client `BR-01`: `92 COMPLETED`, `18 REJECTED`, `17 NETWORK_ERROR` (`72.4%` completed, `13.4%` network failure).
  - Client `BR-02`: `191 COMPLETED`, `14 REJECTED`, `0 NETWORK_ERROR` (`93.2%` completed).
  - Client `BR-03`: `182 COMPLETED`, `25 REJECTED`, `0 NETWORK_ERROR` (`87.9%` completed).

### 4.2 Experiment 2 — High Network Latency (`BR-01`)

- **Timestamps (UTC):** Fault Start `2026-12-16T20:29:53.136287Z` &rarr; Alert Fired `2026-12-16T20:31:02.154391Z` (`MTTD = 69.02 s`) &rarr; Service Restored `2026-12-16T20:31:28.624751Z` (`MTTR = 6.31 s`).
- **Probe & Ping Output:**
  - Baseline Blackbox ICMP RTT: `12.58 ms` (`probe_success = 1.0`).
  - During fault Blackbox samples: `probe_success = 1.0`, RTT elevated from `11.92 ms` to `354.19–376.66 ms` (threshold `0.25 s`).
  - From `BR1-Client`: `5 packets transmitted, 5 received, 0% packet loss, time 803ms; rtt min/avg/max/mdev = 350.404/351.081/353.378/1.151 ms`.
- **Transaction Delta (`tx_delta_full_window`):**
  - Client `BR-01`: `96 COMPLETED`, `9 REJECTED`, `0 NETWORK_ERROR`.
  - Client `BR-02`: `100 COMPLETED`, `5 REJECTED`, `0 NETWORK_ERROR`.
  - Client `BR-03`: `93 COMPLETED`, `11 REJECTED`, `0 NETWORK_ERROR`.

### 4.3 Experiment 3 — Sustained Packet Loss (`BR-01`)

- **Timestamps (UTC):** Fault Start `2026-12-16T20:31:48.620261Z` &rarr; Alert Fired `2026-12-16T20:33:18.631422Z` (`MTTD = 90.01 s`) &rarr; Service Restored `2026-12-16T20:33:42.638105Z` (`MTTR = 2.33 s`).
- **Probe & Ping Output:**
  - Baseline Blackbox ICMP RTT: `3.19 ms` (`probe_success = 1.0`).
  - During fault Blackbox samples: transient probe failures (`probe_success = 0.0`, `3013.36 ms`) driving the 2-minute failure ratio above the `10%` alert threshold (`SustainedPacketLoss`).
  - From `BR1-Client`: `5 packets transmitted, 4 received, 20% packet loss, time 818ms; rtt min/avg/max/mdev = 0.193/0.263/0.432/0.097 ms`.
- **Transaction Delta (`tx_delta_full_window`):**
  - Client `BR-01`: `139 COMPLETED`, `10 REJECTED`, `2 NETWORK_ERROR` (`1.3%` network failure; most TCP traffic recovered via retransmissions).
  - Client `BR-02`: `142 COMPLETED`, `14 REJECTED`, `1 NETWORK_ERROR`.
  - Client `BR-03`: `142 COMPLETED`, `19 REJECTED`, `0 NETWORK_ERROR`.

### 4.4 Experiment 4 — Banking API Outage

- **Timestamps (UTC):** Fault Start `2026-12-16T20:34:47.899301Z` &rarr; Alert Fired `2026-12-16T20:35:44.928566Z` (`MTTD = 57.03 s`) &rarr; Service Restored `2026-12-16T20:36:08.780074Z` (`MTTR = 8.83 s`).
- **Active Alerts During Fault:** `BankingAPIUnavailableOrHighErrorRate: [firing]`; cleared cleanly after `api` restart (`alerts_cleared = true`).
- **Transaction Delta (`tx_delta_during_fault` & `tx_delta_full_window`):**
  - Client counters (`tg`, monotonic across API restarts): During fault `BR-01` (`14 COMPLETED`, `14 NETWORK_ERROR`, `6 REJECTED`), `BR-02` (`7 COMPLETED`, `17 NETWORK_ERROR`, `1 REJECTED`), `BR-03` (`7 COMPLETED`, `17 NETWORK_ERROR`). Over full window: `24–25 NETWORK_ERROR`s per branch.
  - Server counters (`banking_transactions_total`): Because restarting `banking-api` resets in-memory Prometheus counters, raw delta vs. pre-outage snapshot was negative (`-323`, `-417`, `-376`), demonstrating why client-side counters and PostgreSQL persistent records are essential during API restarts.

### 4.5 Experiment 5 — PostgreSQL Outage

- **Timestamps (UTC):** Fault Start `2026-12-16T20:36:36.968531Z` &rarr; Alert Fired `2026-12-16T20:37:36.862562Z` (`MTTD = 59.89 s`) &rarr; Service Restored `2026-12-16T20:38:00.612761Z` (`MTTR = 8.59 s`).
- **Active Alerts During Fault:** `PostgreSQLUnavailable: [firing]` and cascade `BankingAPIUnavailableOrHighErrorRate: [firing]` (API `/health/ready` returned `503` while DB was stopped); all alerts cleared (`alerts_cleared = true`) after restart.
- **Transaction Delta:** During fault (`tx_delta_during_fault`), branch clients recorded `BR-01` (`5 COMPLETED`, `10 NETWORK_ERROR`, `13 REJECTED`), `BR-02` (`11 COMPLETED`, `11 NETWORK_ERROR`, `6 REJECTED`), `BR-03` (`10 COMPLETED`, `11 NETWORK_ERROR`, `6 REJECTED`); full window closed with `BR-01: 58 COMPLETED / 12 NETWORK_ERROR / 23 REJECTED`, `BR-02: 61 COMPLETED / 13 NETWORK_ERROR / 14 REJECTED`, `BR-03: 61 COMPLETED / 13 NETWORK_ERROR / 15 REJECTED`.

### 4.6 Experiment 6 — Increased Transaction Load

- **Workload Parameters:** Concurrent `generator.cli` burst on `BR1-Client`, `BR2-Client`, `BR3-Client` (`15.0 req/s` target per branch, `--concurrency 4`, `45 s`, target aggregate `45.0 req/s`) alongside `1.0 req/s` continuous per-branch background traffic (`start_utc = 2026-12-16T20:39:23.189767Z`, `end_utc = 2026-12-16T20:40:34.782282Z`, total run `elapsed_s = 71.59 s`).
- **Per-Branch Client Measurements (`/tmp/load_BR-0{1,2,3}.json`):**

| Branch Client | Run ID | Attempts | Completed | Business Rejected (`409`) | Network Errors | Avg Latency (ms) | p95 Latency (ms) | Max Latency (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `BR1-Client` (`BR-01`) | `c958055249` | `484` | `452` (`93.39%`) | `32` (`6.61%`) | `0` (`0.00%`) | `228.42` | `644.03` | `5194.31` |
| `BR2-Client` (`BR-02`) | `8beead6cee` | `503` | `458` (`91.05%`) | `44` (`8.75%`) | `1` (`0.20%`) | `218.03` | `645.60` | `5014.48` |
| `BR3-Client` (`BR-03`) | `9ac267098d` | `491` | `451` (`91.85%`) | `40` (`8.15%`) | `0` (`0.00%`) | `227.24` | `656.35` | `4492.89` |
| **Total Burst** | — | **`1,478`** | **`1,361` (`92.08%`)** | **`116` (`7.85%`)** | **`1` (`0.07%`)** | **`224.5` (mean)** | **`~649`** | **`5194.31`** |

- **Server-Side Metrics & Resource Utilization (`docker stats`):**
  - Server-side `http_request_duration_seconds` `p95` increased from `0.0818 s` (`81.8 ms`) baseline to `0.2405 s` (`240.5 ms`) peak (~`2.94x`).
  - API transaction delta in Prometheus across the window: `BR-01: 357 COMPLETED / 53 FAILED`, `BR-02: 372 COMPLETED / 64 FAILED`, `BR-03: 361 COMPLETED / 68 FAILED` (`~1,275` financial tx incl. background; note `BALANCE` reads make up remaining HTTP requests).
  - Container RAM remained bounded inside the `1.238 GiB` WSL2 limit (`banking-api`: `56.27 MiB` &rarr; `79.38 MiB` peak `7.25%` CPU; `banking-postgres`: `47.56 MiB` &rarr; `46.17 MiB`; `banking-loki`: `75.36 MiB` &rarr; `80.71 MiB`; total stack `~400–410 MiB` with zero container restarts or OOM events).

---

## 5. Banking Transaction & Double-Entry Ledger Consistency Verification

Direct SQL audit against `banking-postgres` immediately following all six experiments confirmed strict ACID and double-entry ledger consistency:

- **Customers & Accounts:** `521` customers, `521` accounts (`500` seeded + `21` created by branch clients), **`0` negative account balances**, total sum of balances = **`6,420,099.51 ETB`**.
- **Transactions:** `DEPOSIT` (`1,485 COMPLETED`), `WITHDRAWAL` (`802 COMPLETED`, `189 FAILED`), `TRANSFER` (`775 COMPLETED`, `200 FAILED`). All three branches balanced (`BR-01`: `959/120`, `BR-02`: `1,081/115`, `BR-03`: `1,022/154`).
- **Ledger Entries:**
  - `CREDIT`: `2,260` entries (`1,485 + 775`), sum = `6,544,561.40`.
  - `DEBIT`: `1,577` entries (`802 + 775`), sum = `124,461.89`.
  - Net ledger (`6,544,561.40 - 124,461.89`) = **`6,420,099.51`**, matching total `accounts.balance` to the cent.
- **Zero Integrity Violations:**
  - `unbalanced_transfers = 0` (every transfer has exact matching `DEBIT` and `CREDIT`).
  - `ledger_on_failed_tx = 0` (failed/rejected transactions wrote zero ledger postings).
  - `account_balance_mismatch_vs_ledger = 0` (all `521` accounts equal their exact `CREDIT - DEBIT` ledger history).
  - `idempotency_records = 2,930`.

---

## 6. Grafana Dashboard Evidence

All four provisioned dashboards were captured via headless Chromium (`1440x1050`, UTC `now-1h` window) showing zero "No data" panels across all 21 dashboard visualizations:

1. **Dashboard 01 — Network Observability (GNS3 & Probes)** ([01-network-observability.png](screenshots/01-network-observability.png)):
   ![Dashboard 01 - Network Observability](screenshots/01-network-observability.png)
   Captures `BR-01` ICMP reachability drop during Exp 1 (`~20:26`), RTT spikes (`3 s` timeout during Exp 1, `~350 ms` during Exp 2, `3 s` API probe spikes during Exp 4/5), inferred packet loss (`~62%` during Exp 1 and `~12–20%` during Exp 3), and SNMP router octet traffic spiking to `~42 kB/s` during Exp 6.

2. **Dashboard 02 — Banking API & PostgreSQL Health** ([02-api-postgresql-health.png](screenshots/02-api-postgresql-health.png)):
   ![Dashboard 02 - Banking API & PostgreSQL Health](screenshots/02-api-postgresql-health.png)
   Captures `Banking API Up` dip during Exp 4, `PostgreSQL Up` dip during Exp 5, DB size (`14.6 MiB`), p50/p95 API latency surge during DB outage recovery & Exp 6 load burst, and PostgreSQL commit/rollback rates (`~67 ops/s` peak).

3. **Dashboard 03 — Banking Transactions & Branches** ([03-banking-transactions.png](screenshots/03-banking-transactions.png)):
   ![Dashboard 03 - Banking Transactions & Branches](screenshots/03-banking-transactions.png)
   Captures per-branch `COMPLETED`/`FAILED` throughput across all 4 channels (`API`, `ATM`, `BRANCH`, `POS`), success ratio stability (`~80–100%` normal, dip to `~70%` on fault), and branch client `COMPLETED` vs `NETWORK_ERROR` vs `REJECTED` curves.

4. **Dashboard 04 — Incident Correlation (Network + Transactions + Logs)** ([04-incident-correlation.png](screenshots/04-incident-correlation.png)):
   ![Dashboard 04 - Incident Correlation](screenshots/04-incident-correlation.png)
   Correlates `BR-01` ICMP reachability and RTT directly against client vs. API transaction outcomes and structured JSON application logs ingested into Loki via Grafana Alloy (containing `correlation_id`, `channel`, `transaction_type`, and `status`).

---

## 7. Observations & Limitations

1. **Counter Resets on Container Restart:** In Experiment 4, restarting `banking-api` reset its in-process Prometheus `banking_transactions_total` counter, producing negative deltas when comparing post-restart samples to pre-outage snapshots. Long-lived branch client metrics and PostgreSQL persistence remained accurate and are essential to pair with server-side PromQL `increase()` / `rate()` queries.
2. **Packet Loss Alert Window vs. `tc netem` Statistical Variance:** Because `SustainedPacketLoss` evaluates ICMP probe failure over a sliding `2m` window (`>10%` failure for `45s`), `MTTD` (`90.01 s`) was naturally longer than direct `up == 0` alerts (`52.75–59.89 s`). Even under `30%` loss, TCP retransmissions kept branch HTTP traffic mostly successful (`2` client `NETWORK_ERROR`s vs. `139` completed).
3. **`HighTransactionFailureRate` Alert Not Triggered by Healthy Burst Load:** Under `~32.8 req/s` aggregate load (`45 req/s` target), the API remained well below the `>30%` failure threshold (`7.85%` business `409`s + `0.07%` network errors; `p95` `0.2405 s`). Higher load (`50–100+ req/s` with single uvicorn worker on an 8 GB host) or intentional database lock contention would be required to saturate workers into HTTP `503`/timeouts.
4. **Constrained Workstation Memory (`7.65 GiB` Total / `1.238 GiB` WSL2 Limit):** Operating GNS3 VM (`1,962 MiB`) alongside 9 Docker observability/banking containers left `~511 MiB` free Windows physical RAM during peak runs, justifying conservative traffic rates (`1.0 req/s` steady state, `45 req/s` bounded burst).
5. **Windows Host-Only NAT Behavior:** Windows Internet Connection Sharing / NAT is not needed for branch-to-API routing because static Windows routes (`10.252.0.0/16` &rarr; `10.250.0.2`) carry packets through VirtualBox Host-Only `Ethernet 2` directly to `10.250.0.1:8000`; source-based firewall rules restrict `TCP/8000` exclusively to `10.252.0.0/16` and `10.250.0.0/24`.
6. **Single Run per Scenario in Live Lab:** Each of the six live scenarios was executed once end-to-end (with `try/finally` restoration) rather than `N=3` repetitions per scenario due to host memory/time constraints; all automated static/unit/integration suites pass alongside this single-run live evidence.
