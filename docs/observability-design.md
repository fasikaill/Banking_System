# Observability Design (Phase 3)

## 1. Telemetry Architecture

| Component | Image & Tag | Purpose | Host Exposure |
|---|---|---|---|
| `prometheus` | `prom/prometheus:v2.55.1` | Scrapes API, exporters, and probes every `15s` | `127.0.0.1:9090` |
| `grafana` | `grafana/grafana-oss:11.3.1` | Dashboards & alerting UI | `127.0.0.1:3000` |
| `loki` | `grafana/loki:3.3.1` | Log storage (TSDB `v13`) | Internal `monitoring_net` only |
| `alloy` | `grafana/alloy:v1.5.1` | Tails `api_logs` (`:ro`) and pushes JSON logs to Loki | Internal `monitoring_net` only |
| `postgres-exporter` | `prometheuscommunity/postgres-exporter:v0.16.0` | PostgreSQL connection, commit/rollback, DB size metrics | Internal `monitoring_net` only |
| `blackbox-exporter` | `prom/blackbox-exporter:v0.25.0` | HTTP, TCP, and ICMP probes | Internal `monitoring_net` / `api_net` |
| `snmp-exporter` | `prom/snmp-exporter:v0.26.0` | SNMP v2c MIB-2 polling adapter for GNS3 routers | Internal `monitoring_net` only |

## 2. Log Pipeline Without Docker Socket

To satisfy `Master_Plan.md` §7.2 ("Do not mount the Docker socket into services unless there is a specifically reviewed need"), `api` writes structured single-line JSON logs to `stdout` and `/var/log/banking/api.log` on the `banking_api_logs` volume. `alloy` mounts `banking_api_logs` read-only (`:ro`), extracts only low-cardinality labels (`level`, `branch_id`, `channel`, `transaction_type`, `status`), and forwards the full JSON body (preserving `correlation_id` and `transaction_id` for LogQL `| json` filtering) to `loki`.

## 3. Low-Cardinality Guarantees

- `account_id`, `transaction_id`, `customer_id`, and `correlation_id` are never used as Prometheus metric labels or Loki stream labels.
- Prometheus `route` labels resolve from FastAPI route templates (`/api/v1/accounts/{account_id}/balance`) or `"unmatched"`.
