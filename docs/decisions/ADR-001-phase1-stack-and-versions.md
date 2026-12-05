# ADR-001: Phase 1 Stack, Packaging, and Pinned Versions

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

`Master_Plan.md` requires a Dockerized FastAPI + PostgreSQL MVP with SQLAlchemy 2.x, Alembic, Pydantic validation, structured JSON logging, Prometheus `/metrics`, pinned image tags, and reproducible dependency versions. We also need `docker compose run --rm api pytest` to work cleanly on a student laptop (~7.65 GB RAM).

## Decision

1. Pin Docker base images to `python:3.12.8-slim-bookworm` and `postgres:16.6-alpine`.
2. Pin Python packages in `banking-app/requirements.txt` and `banking-app/requirements-dev.txt`.
3. Install `requirements-dev.txt` in the Phase 1 lab image so `docker compose run --rm api pytest` and `ruff` checks run directly inside the container without requiring a separate test Dockerfile target.
4. Keep PostgreSQL on an internal-only Docker bridge network (`internal_net`) and bind the API port to `127.0.0.1` by default via `API_BIND_HOST`.

## Consequences

- Reproducible builds with no `:latest` tags.
- Lightweight container memory footprint suitable for 8 GB RAM workstations.
- Production hardening (later phase or real deployment) would split test dependencies into a multi-stage test target.
