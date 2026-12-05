# Phase 6 Failure Injection Experiment Plan & Results Report

> **Honesty & Data Integrity Notice:** Live Docker Desktop and GNS3 fault-injection experiments have **not** been executed on the authoring workstation because WSL2/Docker Desktop and GNS3 are not enabled/installed there. No MTTD, MTTR, latency, or packet-loss measurements are fabricated below. Use `scripts/run_failure_experiments.py` and `network/scripts/inject_wan_fault.sh` in the live lab to populate this table.

## 1. Metric Definitions

- **MTTD (Mean Time to Detect):** `alert_fired_utc - fault_start_utc` (seconds from fault injection until Prometheus/Grafana alert enters `firing` state).
- **MTTR (Service Restoration Definition):** `service_restored_utc - restore_initiated_utc` (seconds until `/health/ready` returns HTTP `200` or branch client resumes `COMPLETED` transactions). Alert-resolution time is recorded separately.
- **Target:** Detection within 120 seconds of fault onset.

## 2. Planned Scenarios & Execution Commands

| # | Scenario | Fault Injection Method | Expected Alert | Target Repeat Count | Status |
|---|---|---|---|---|---|
| 1 | Branch WAN disconnection (`BR-01`) | On GNS3 `BR-1`: `./network/scripts/inject_wan_fault.sh down eth0` | `BranchUnreachable` | 3 | Pending live GNS3 lab |
| 2 | High branch latency (`BR-01`) | On GNS3 `BR-1`: `./network/scripts/inject_wan_fault.sh delay eth0 350ms` | `HighBranchLatency` | 3 | Pending live GNS3 lab |
| 3 | Sustained packet loss (`BR-01`) | On GNS3 `BR-1`: `./network/scripts/inject_wan_fault.sh loss eth0 25%` | `SustainedPacketLoss` | 3 | Pending live GNS3 lab |
| 4 | Banking API failure | `python scripts/run_failure_experiments.py --scenario api-outage` | `BankingAPIUnavailableOrHighErrorRate` | 3 | Pending live Docker lab |
| 5 | PostgreSQL unavailability | `python scripts/run_failure_experiments.py --scenario postgres-outage` | `PostgreSQLUnavailable` | 3 | Pending live Docker lab |
| 6 | Increased transaction volume | Run `traffic-generator` with `--rate 20`, `--rate 50`, `--rate 100` | Latency / `HighTransactionFailureRate` | 3 | Pending live Docker lab |

## 3. Recorded Measurements

| Scenario | Run # | Fault Start (UTC) | Alert Fired (UTC) | MTTD (s) | Restored (UTC) | MTTR (s) | Observed Success Rate Change |
|---|---|---|---|---|---|---|---|
| 1–6 | — | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Execute in live Docker + GNS3 lab* |
