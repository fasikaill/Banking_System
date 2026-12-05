# ADR-003: Structured Log Collection with Grafana Alloy Without Mounting Docker Socket

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

`Master_Plan.md` §5.2 specifies Grafana Alloy forwarding structured JSON logs to Loki, while §7.2 states: *"Do not mount the Docker socket into services unless there is a specifically reviewed need"* and *"Use read-only mounts for configuration and logs when practical."*

## Decision

Configure the FastAPI container (`api`) to write structured single-line JSON logs both to `stdout` (for `docker compose logs`) and to `/var/log/banking/api.log` (via `LOG_FILE_PATH` backed by named volume `banking_api_logs`). Mount `banking_api_logs` read-only (`:ro`) into the `alloy` container and configure `local.file_match` + `loki.source.file` in `monitoring/alloy/config.alloy`.

## Consequences

- Eliminates privileged `/var/run/docker.sock` access from the `alloy` container.
- Keeps log volume access read-only on `alloy`.
- Verified end-to-end in GitHub Actions CI (`phase3-observability-smoke`) by querying Loki's `/loki/api/v1/query_range` endpoint.
