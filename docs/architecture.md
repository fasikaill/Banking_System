# Architecture Overview (Phase 0 & Phase 1)

This document records the implemented architecture and pinned software versions for the Phase 1 Banking Application MVP. It follows `Master_Plan.md`.

## 1. Scope & Safety Boundaries

- **Educational simulation only:** All customers, accounts, branch IDs (`BR-01`, `BR-02`, `BR-03`, `HO-01`), balances, and transactions are synthetic.
- **No authentication in Phase 1:** Per the Phase 1 scope in `Master_Plan.md`, authentication/authorization is intentionally omitted for local lab demonstration. Do not expose the API to public networks.
- **Network isolation:**
  - `postgres` is attached only to `internal_net` (`internal: true`) with no host port published by default.
  - `api` is attached to `internal_net` (to reach PostgreSQL) and `api_net` (to publish port `8000` on `${API_BIND_HOST:-127.0.0.1}`).

## 2. Phase 1 Component Architecture

```text
Client / Traffic / GNS3 (future)
        │  HTTP + X-Correlation-ID + Idempotency-Key
        ▼
┌─────────────────────────────────────────────────┐
│ api (FastAPI + Uvicorn, non-root appuser)       │
│  ├── ObservabilityMiddleware (correlation, logs,│
│  │   Prometheus HTTP counters/histograms/gauge) │
│  ├── /api/v1/accounts, /api/v1/transactions     │
│  ├── /health/live, /health/ready, /metrics      │
│  └── SQLAlchemy 2.x + Alembic                   │
└───────────────────────┬─────────────────────────┘
                        │ internal_net (TCP 5432)
                        ▼
┌─────────────────────────────────────────────────┐
│ postgres (PostgreSQL 16.6 Alpine)               │
│  └── Named volume: banking_pgdata               │
└─────────────────────────────────────────────────┘
```

## 3. Pinned Versions Manifest

### Container Images
| Service | Image | Tag |
|---|---|---|
| `api` base | `python` | `3.12.8-slim-bookworm` |
| `postgres` | `postgres` | `16.6-alpine` |

### Python Dependencies (`banking-app/requirements.txt` & `requirements-dev.txt`)
| Package | Pinned Version | Role |
|---|---|---|
| `fastapi` | `0.165.1` | Web API & OpenAPI schema |
| `uvicorn` | `0.55.0` | ASGI server |
| `sqlalchemy` | `2.1.10` | ORM & database transaction/lock control |
| `alembic` | `1.20.1` | Schema migrations |
| `pydantic` | `2.14.4` | Strict input/output validation |
| `pydantic-settings` | `2.16.4` | Environment configuration |
| `psycopg[binary]` | `3.3.9` | PostgreSQL v3 driver |
| `prometheus-client` | `0.26.0` | Prometheus `/metrics` exposition |
| `python-dotenv` | `1.2.4` | `.env` file loading |
| `httpx` | `0.29.0` | TestClient & smoke test HTTP client |
| `pytest` | `9.2.0` | Automated unit & integration tests |
| `ruff` | `0.17.6` | Formatting & static linting |
| `pyyaml` | `6.0.4` | YAML validation support |
