# Security & Hardening Review (Phase 7)

## Verified Controls

1. **Synthetic Data Isolation:** Zero connections to CBE production networks, customer records, or real IP plans. Fictional lab subnets (`10.250.0.0/16`–`10.255.0.0/24`), fictional customer/account numbers (`CUST-LAB-*`, `ACC-LAB-*`), and `ETB` demo currency only.
2. **Database Network Isolation:** `postgres` is attached exclusively to `internal_net` (`internal: true`); port `5432` is never published to host interfaces by default.
3. **Loopback-First Exposure:** `api` (`8000`), `prometheus` (`9090`), `grafana` (`3000`), and `traffic-generator` (`9105`) bind to `127.0.0.1` by default. `loki`, `alloy`, `postgres-exporter`, `blackbox-exporter`, and `snmp-exporter` have no host port mappings.
4. **Least Privilege Containers:**
   - `api` runs as non-root `appuser` (`uid 10001`).
   - `traffic-generator` runs as non-root `genuser` (`uid 10002`).
   - No container mounts `/var/run/docker.sock`.
   - All monitoring configuration files and `alloy`'s `/var/log/banking` volume are mounted read-only (`:ro`).
5. **Secrets & Log Hygiene:** `.env` is excluded by `.gitignore`; only `.env.example` with placeholders is committed. `JsonLogFormatter` enforces a strict field allowlist and never serializes passwords, headers, or `DATABASE_URL`.
6. **Pinned Dependencies:** All Docker image tags and Python packages in `requirements*.txt` use explicit versions (zero `:latest` tags).

## Documented Lab Limitations

- **No API Authentication/TLS:** Per `Master_Plan.md`, authentication and TLS termination are intentionally omitted in this local prototype. When binding `API_BIND_HOST` to a GNS3 lab adapter (`10.250.0.1`), restrict port `8000` to the lab subnet via host firewall rules.
- **Default Grafana Password Must Be Changed:** Replace `GRAFANA_ADMIN_PASSWORD` in `.env` before starting Compose.
