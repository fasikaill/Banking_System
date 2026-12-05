# ADR-002: Money Representation, Deterministic Locking, and Idempotency

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Although this prototype simulates synthetic ETB transactions for an observability lab, `Master_Plan.md` requires strict financial correctness: exact decimal math, no overdrafts, concurrency safety without deadlocks, ledger reconciliation, and safe write retries.

## Decision

1. **Exact Decimal Input/Storage:** Reject JSON `float` values in Pydantic schemas (`PositiveMoney`, `NonNegativeMoney`) and enforce scale `<= 2`, storing `NUMERIC(18, 2)` in PostgreSQL.
2. **Ledger Invariant:** Even opening balances on new or seeded accounts create a `DEPOSIT` transaction and `CREDIT` ledger entry, preserving `SUM(CREDIT) - SUM(DEBIT) == accounts.balance` across all accounts.
3. **Deterministic Row Locking:** Account updates use `SELECT ... ORDER BY id ASC FOR UPDATE` so concurrent bidirectional transfers (`A -> B` and `B -> A`) acquire row locks in a consistent order, avoiding deadlocks.
4. **Idempotency Table:** Store `(idempotency_key, operation, request_hash, response_status, response_body)` in `idempotency_records` in the same DB transaction as the financial mutation. Retries with matching payloads replay the stored response; conflicting payloads return `409 IDEMPOTENCY_KEY_CONFLICT`.

## Consequences

- Prevents floating-point drift, lost updates, double-charging on retries, and transfer deadlocks.
- Note: Local unit/integration tests falling back to SQLite without PostgreSQL must emulate row serialization via `BEGIN IMMEDIATE`; full `SELECT ... FOR UPDATE` verification requires running `pytest` against PostgreSQL in Docker Compose.
