# Banking System and Network Observability Prototype

> **Educational Simulation Only:** This repository implements an isolated synthetic banking API and database prototype for academic/internship research (Addis Ababa University — Computer Engineering Stream). It uses **synthetic data only** and **must never** connect to Commercial Bank of Ethiopia (CBE) production systems, real customer records, or confidential internal networks.

**Current milestone:** Phases 0–3 & 5 verified in Docker/PostgreSQL CI; Phase 4 GNS3 configs, Phase 6 fault-injection harness, and Phase 7 hardening/runbooks/demo docs authored (pending live GNS3 + Docker Desktop lab execution on host).  
**Source of truth:** [Master_Plan.md](Master_Plan.md)

---

## Implemented in Phase 1

- **FastAPI application (`banking-app/app/`):**
  - Versioned endpoints under `/api/v1`:
    - `POST /api/v1/accounts` — Create synthetic customer and account (with optional opening deposit)
    - `GET /api/v1/accounts/{account_id}` — Retrieve safe synthetic account metadata
    - `GET /api/v1/accounts/{account_id}/balance` — Retrieve current account balance
    - `POST /api/v1/transactions/deposit` — Credit account atomically
    - `POST /api/v1/transactions/withdrawal` — Debit account atomically (rejects insufficient funds)
    - `POST /api/v1/transactions/transfer` — Atomic debit/credit across two accounts with deterministic row-lock ordering
    - `GET /api/v1/transactions/{transaction_id}` — Retrieve transaction and ledger entries
  - Observability endpoints:
    - `GET /health/live` — Process liveness
    - `GET /health/ready` — Database connectivity readiness (`200` / `503`)
    - `GET /metrics` — Low-cardinality Prometheus metrics (`http_requests_total`, `http_request_duration_seconds`, `http_requests_in_flight`, `banking_transactions_total`, `banking_transaction_duration_seconds`)
- **Financial correctness & safety:**
  - Exact `Decimal` (Python) and `NUMERIC(18, 2)` (PostgreSQL) monetary handling; JSON floats and >2 decimal places are rejected.
  - Balanced `ledger_entries` (`SUM(CREDIT) - SUM(DEBIT) == accounts.balance`) committed in the same database transaction as balance updates.
  - Deterministic ascending UUID row locking (`SELECT ... ORDER BY id ASC FOR UPDATE`) to prevent transfer deadlocks.
  - Write idempotency via `Idempotency-Key` header (or `idempotency_key` body field) backed by `idempotency_records`.
- **Database & seeding:**
  - SQLAlchemy 2.x models and Alembic initial migration (`0001_initial_schema`).
  - Deterministic, safe-to-rerun seed script (`python -m app.db.seed`) creating **500** synthetic accounts across `BR-01`, `BR-02`, and `BR-03`.
- **Structured JSON logging:**
  - Single-line JSON logs with `X-Correlation-ID` propagation and strict field allowlisting (no secrets, passwords, or database URLs).

## Repository Layout

```text
banking-observability-prototype/
├── Master_Plan.md
├── README.md
├── .gitignore
├── .env.example
├── .github/
│   └── workflows/
│       └── ci.yml
├── docker-compose.yml
├── docker-compose.override.yml.example
├── Makefile
├── docs/
│   ├── architecture.md
│   ├── api-contract.md
│   ├── database-design.md
│   ├── network-integration.md
│   └── decisions/
│       ├── ADR-001-phase1-stack-and-versions.md
│       └── ADR-002-money-locking-and-idempotency.md
├── banking-app/
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   ├── app/
│   └── tests/
└── scripts/
    └── smoke_test.py
```

## Docker Services & Ports

| Service | Image / Build | Network | Host Port Exposure |
|---|---|---|---|
| `postgres` | `postgres:16.6-alpine` | `internal_net` only | None (private to Docker internal network) |
| `api` | `./banking-app` (`python:3.12.8-slim-bookworm`) | `internal_net`, `api_net` | `${API_BIND_HOST:-127.0.0.1}:${API_PORT:-8000}:8000` |
| `prometheus` | `prom/prometheus:v2.55.1` | `monitoring_net`, `api_net` | `127.0.0.1:${PROMETHEUS_PORT:-9090}:9090` |
| `grafana` | `grafana/grafana-oss:11.3.1` | `monitoring_net` | `127.0.0.1:${GRAFANA_PORT:-3000}:3000` |
| `loki` | `grafana/loki:3.3.1` | `monitoring_net` | None (internal only) |
| `alloy` | `grafana/alloy:v1.5.1` | `monitoring_net` | None (internal only; `:ro` log mount) |
| `postgres-exporter` | `prometheuscommunity/postgres-exporter:v0.16.0` | `internal_net`, `monitoring_net` | None (internal only) |
| `blackbox-exporter` | `prom/blackbox-exporter:v0.25.0` | `monitoring_net`, `api_net` | None (internal only) |
| `snmp-exporter` | `prom/snmp-exporter:v0.26.0` | `monitoring_net` | None (internal only) |
| `traffic-generator` (`traffic` profile) | `./traffic-generator` (`python:3.12.8-slim-bookworm`) | `api_net` | `127.0.0.1:${TG_METRICS_PORT:-9105}:9105` |

Persistent volumes: `banking_pgdata`, `banking_api_logs`, `banking_prometheus_data`, `banking_loki_data`, `banking_grafana_data`, `banking_alloy_data`.

## Quickstart (Docker Compose)

1. **Create `.env` from `.env.example`:**
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and set a strong lab `POSTGRES_PASSWORD` (and keep `DATABASE_URL` consistent with it).

2. **Validate Compose configuration:**
   ```bash
   docker compose config
   ```

3. **Build and start the stack:**
   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. **Apply database migrations:**
   ```bash
   docker compose exec api alembic upgrade head
   ```

5. **Seed 500 synthetic accounts (safe to rerun):**
   ```bash
   docker compose exec api python -m app.db.seed
   ```

6. **Run automated tests inside the container (against SQLite fallback or PostgreSQL):**
   ```bash
   docker compose run --rm api pytest
   ```
   To run the test suite specifically against a dedicated test PostgreSQL database, pass `TEST_DATABASE_URL`:
   ```bash
   docker compose run --rm -e TEST_DATABASE_URL="postgresql+psycopg://<user>:<password>@postgres:5432/<test_db>" api pytest
   ```

7. **Run the API smoke test from host:**
   ```bash
   python scripts/smoke_test.py --base-url http://127.0.0.1:8000
   ```

8. **View structured JSON logs:**
   ```bash
   docker compose logs -f api postgres
   ```

9. **Stop services (preserves PostgreSQL data volume):**
   ```bash
   docker compose down
   ```

10. **Stop services and DELETE local database volume (destructive — erases all local DB data):**
    ```bash
    docker compose down -v
    ```

## Running Tests Locally Without Docker

```bash
cd banking-app
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
ruff check app tests
pytest
```

> **Note:** When `TEST_DATABASE_URL` is not set, `pytest` uses an isolated temporary SQLite database and runs the Alembic migration (`upgrade head`) against it. PostgreSQL-specific `SELECT ... FOR UPDATE` row locking and container startup health checks must be verified in Docker Compose.

## Security Limitations (Phase 1 MVP)

- **No authentication/authorization:** Intentional for Phase 1 local lab focus. Bind `API_BIND_HOST=127.0.0.1` for local development or restrict to a dedicated GNS3 host-only adapter with host firewall rules in Phase 4.
- **Not for real money:** All currencies (`ETB` default) and accounts are simulated.

## Phases 4–7 Artifacts & Documentation

- **Phase 4 (GNS3 Network Templates):** [docs/ip-addressing-plan.md](docs/ip-addressing-plan.md), [docs/network-integration.md](docs/network-integration.md), [network/gns3/README.md](network/gns3/README.md), [docs/gns3-topology.md](docs/gns3-topology.md) (Windows setup, verification status), [docs/ospf-configuration.md](docs/ospf-configuration.md), topology built by [build_topology.py](network/gns3/build_topology.py), `docker-compose.gns3.yml`, `monitoring/prometheus/prometheus.gns3.yml`, `network/router-configs/`, `network/client-configs/`, `network/scripts/inject_wan_fault.sh`. *(Requires GNS3 on the lab workstation for live topology verification.)*
- **Phase 5 (Dashboards & Alerting):** Four Grafana dashboards in `monitoring/grafana/dashboards/` and six alert rules in `monitoring/prometheus/alert-rules.yml`.
- **Phase 6 (Failure Injection Harness):** `scripts/run_failure_experiments.py` and [docs/test-results/phase6-experiment-report.md](docs/test-results/phase6-experiment-report.md) *(live measurements pending Docker + GNS3 lab run)*.
- **Phase 7 (Hardening & Demo):** [docs/security-review.md](docs/security-review.md), [docs/runbooks/incident-triage.md](docs/runbooks/incident-triage.md), [docs/demo-guide.md](docs/demo-guide.md), and ADRs under `docs/decisions/`.

## Phase 2 — Synthetic Traffic Generator

Run the configurable traffic generator on demand (requires `api` and `postgres` running):

```bash
# Run deterministic concurrent batch of 120 requests and reconcile with PostgreSQL
docker compose --profile traffic run --rm traffic-generator \
  python -m generator.cli --base-url http://api:8000 --rate 50 --concurrency 4 --max-requests 120 --seed 20261205 \
  --reconcile-db-url "postgresql+psycopg://<user>:<password>@postgres:5432/<db>"

# Or run continuously with Prometheus client metrics exposed on 127.0.0.1:9105/metrics
docker compose --profile traffic up --build -d traffic-generator
```
