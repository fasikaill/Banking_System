# Demonstration & Experiment Reproduction Guide (Phase 7)

Follow this reproducible workflow to bring up the Docker + GNS3 lab, generate continuous multi-branch banking traffic, execute the six sequential fault-injection/load experiments, and verify ACID ledger consistency.

---

## 1. Prerequisites & Environment

- GNS3 Desktop + GNS3 VM running the `bank-network-lab` project (`DC-R1`, `WAN-R1`, `HO-R1`, `BR-1`, `BR-2`, `BR-3`, `BR1-Client`, `BR2-Client`, `BR3-Client`, `Docker-Host`).
- Windows Host-Only adapter (`10.250.0.1/24`), return route (`10.252.0.0/16 -> 10.250.0.2`), and host firewall rule allowing `10.252.0.0/16` to TCP `8000`.
- `.env` configured from `.env.example` with `API_BIND_HOST=10.250.0.1`, `POSTGRES_PASSWORD`, and `GRAFANA_ADMIN_PASSWORD`.

---

## 2. Start & Verify the Banking + Monitoring Stack

```powershell
# Start banking-api, PostgreSQL, Prometheus (GNS3 config), Grafana, Loki, Alloy, and exporters
docker compose -f docker-compose.yml -f docker-compose.gns3.yml up --build -d --wait

# Apply migrations & ensure >=500 synthetic accounts exist (idempotent check)
docker compose -f docker-compose.yml -f docker-compose.gns3.yml exec api alembic upgrade head
docker compose -f docker-compose.yml -f docker-compose.gns3.yml exec api python -m app.db.seed

# Verify API readiness on the GNS3 lab interface
curl http://10.250.0.1:8000/health/ready
python scripts/smoke_test.py --base-url http://10.250.0.1:8000
```

Inspect Prometheus targets at `http://127.0.0.1:9090/targets` (confirm `banking-api`, `postgres-exporter`, `blackbox-icmp-branches`, `snmp-gns3-routers`, and `traffic-generator` are `UP`) and open Grafana at `http://127.0.0.1:3000` (dashboards `01` through `04`).

---

## 3. Start Continuous Branch Traffic (Inside GNS3 Branch Clients)

On the GNS3 VM (or via container consoles), launch `generator.cli` on `BR1-Client` (`BR-01`), `BR2-Client` (`BR-02`), and `BR3-Client` (`BR-03`) at a workstation-safe baseline rate (`1.0 req/s` each) with Prometheus metrics enabled on port `9105`:

```bash
# Example on BR1-Client (repeat for BR-02 on BR2-Client, BR-03 on BR3-Client with unique SEEDs)
BRANCH_ID=BR-01 API_BASE_URL=http://10.250.0.1:8000 RATE=1.0 SEED=20261201 \
  sh /opt/lab/run_branch_client.sh --enable-metrics-server --metrics-port 9105
```

> **Note:** If you only want local container-to-container traffic without GNS3, use `docker compose --profile traffic up --build -d traffic-generator`.

---

## 4. Run Sequential Fault & Load Experiments

Run **one** scenario at a time and always restore/clear alerts before starting the next:

### Scenarios 1–3: Branch WAN Faults (`BR-1`)

Run `/opt/lab/inject_wan_fault.sh` on `BR-1` (ensuring `restore eth0` runs on exit):

```bash
# Scenario 1 — Branch WAN disconnection (triggers BranchUnreachable)
./network/scripts/inject_wan_fault.sh down eth0
# Observe Prometheus alerts & Dashboard 04 (Branch ID = BR-01), then restore:
./network/scripts/inject_wan_fault.sh restore eth0

# Scenario 2 — High branch latency (triggers HighBranchLatency)
./network/scripts/inject_wan_fault.sh delay eth0 350ms
./network/scripts/inject_wan_fault.sh restore eth0

# Scenario 3 — Sustained packet loss (triggers SustainedPacketLoss)
./network/scripts/inject_wan_fault.sh loss eth0 30%
./network/scripts/inject_wan_fault.sh restore eth0
```

Alternatively, GNS3 link filters (`wan_link_delay_ms` / `packet_loss` via GNS3 API `PUT /v2/projects/{project_id}/links/{link_id}`) can emulate symmetric WAN latency and loss on links without modifying router interfaces.

### Scenarios 4–5: API & PostgreSQL Outages

```powershell
# Export COMPOSE_FILE so docker compose calls include the GNS3 override
$env:COMPOSE_FILE = "docker-compose.yml;docker-compose.gns3.yml"

# Scenario 4 — Banking API failure (triggers BankingAPIUnavailableOrHighErrorRate)
python scripts/run_failure_experiments.py --scenario api-outage --api-url http://10.250.0.1:8000

# Scenario 5 — PostgreSQL unavailability (triggers PostgreSQLUnavailable)
python scripts/run_failure_experiments.py --scenario postgres-outage --api-url http://10.250.0.1:8000

Remove-Item Env:COMPOSE_FILE
```

> Both scenarios guarantee `docker compose start` restoration inside `try/finally` and assert that Prometheus alerts fire and clear cleanly (`--prom-url http://127.0.0.1:9090`).

### Scenario 6: Increased Transaction Load

Execute bounded bursts concurrently on `BR1-Client`, `BR2-Client`, and `BR3-Client` (`15 req/s` each, concurrency `4`, `45 s`):

```bash
python3 -m generator.cli --base-url http://10.250.0.1:8000 --branches BR-01 --rate 15 --concurrency 4 --duration 45 --seed 20261211
```

Watch API p95 latency (`Dashboard 02`), transaction rate by branch/channel (`Dashboard 03`), and container memory via `docker stats --no-stream`.

---

## 5. Verify Ledger Integrity & Clean Up

Confirm zero negative balances, zero unbalanced transfers, and exact balance-to-ledger reconciliation in PostgreSQL:

```powershell
@"
SELECT count(*) AS total_accounts, count(*) FILTER (WHERE balance < 0) AS negative_balances, SUM(balance) AS total_balance FROM accounts;
SELECT count(*) AS account_balance_mismatch_vs_ledger FROM (
  SELECT a.id FROM accounts a
  LEFT JOIN ledger_entries l ON l.account_id = a.id
  GROUP BY a.id, a.balance
  HAVING a.balance <> COALESCE(SUM(CASE WHEN l.entry_direction='CREDIT' THEN l.amount ELSE -l.amount END), 0)
) m;
"@ | docker compose -f docker-compose.yml -f docker-compose.gns3.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

To run configuration, unit, and smoke verification checks:

```powershell
python network/tests/check_configs.py
python network/gns3/build_topology.py --dry-run
python scripts/smoke_test.py --base-url http://10.250.0.1:8000
```
