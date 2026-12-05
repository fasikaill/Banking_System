# Demonstration Guide (Phase 7)

Follow this script to demonstrate normal operation, fault correlation, and recovery:

1. **Start stack & seed data:**
   ```bash
   cp .env.example .env   # set POSTGRES_PASSWORD and GRAFANA_ADMIN_PASSWORD
   docker compose up --build -d --wait
   docker compose exec api alembic upgrade head
   docker compose exec api python -m app.db.seed
   ```
2. **Start normal synthetic traffic:**
   ```bash
   docker compose --profile traffic up --build -d traffic-generator
   ```
   Open Grafana at `http://127.0.0.1:3000` and inspect dashboards `01` through `04`.
3. **Demonstrate application/database fault correlation:**
   ```bash
   python scripts/run_failure_experiments.py --scenario api-outage
   ```
   Observe `BankingAPIUnavailableOrHighErrorRate` firing in Prometheus (`http://127.0.0.1:9090/alerts`) and Grafana, client `NETWORK_ERROR` spikes in `traffic-generator` metrics, and automatic recovery once `api` restarts.
4. **Demonstrate branch-isolated WAN fault (requires GNS3 lab connected):**
   - Run `network/client-configs/run_branch_client.sh` on `BR-1`, `BR-2`, `BR-3`.
   - On `BR-1`, run `./network/scripts/inject_wan_fault.sh down eth0`.
   - Select `BR-01` in dashboard **04 - Incident Correlation** to show `BR-01` unreachable while `BR-02` and `BR-03` remain healthy.
   - Restore with `./network/scripts/inject_wan_fault.sh restore eth0`.
5. **Reconcile & stop cleanly:**
   ```bash
   python scripts/smoke_test.py --base-url http://127.0.0.1:8000
   docker compose --profile traffic down
   ```
