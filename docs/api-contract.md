# Banking API Contract (v1)

Base path for banking resources: `/api/v1`  
Observability endpoints: `/health/live`, `/health/ready`, `/metrics`  
Interactive OpenAPI docs: `/docs` and `/openapi.json`

## Common Headers & Conventions

- **`X-Correlation-ID` (Request / Response):** Optional client-supplied correlation ID (`^[A-Za-z0-9._-]{1,64}$`). If omitted or invalid, the API generates a UUIDv4. Returned on every response and included in structured JSON logs.
- **`Idempotency-Key` (Request Header):** Supported on all write endpoints (`POST /api/v1/accounts`, `/deposit`, `/withdrawal`, `/transfer`). Can also be supplied as `idempotency_key` in the JSON body; if both are present, they must match. Replaying the same key + same payload returns the stored response with `X-Idempotent-Replay: true` without re-applying the mutation. Reusing a key with a different payload returns `409 Conflict` (`IDEMPOTENCY_KEY_CONFLICT`).
- **Monetary values:** Exact decimal values with up to 2 decimal places (`> 0` for transactions, `>= 0` for initial account balance). JSON floats are rejected to avoid binary floating-point rounding bugs; submit amounts as strings (`"150.25"`) or integers (`150`). Responses serialize amounts as fixed-scale decimal strings (`"150.25"`).
- **Bounded enums:**
  - `branch_id`: `BR-01`, `BR-02`, `BR-03`, `HO-01`
  - `channel`: `BRANCH`, `ATM`, `POS`, `API`
  - `currency`: `ETB` (demo synthetic currency only)
- **Timestamps:** UTC ISO 8601.

## Endpoints

| Method | Path | Description | Success Status |
|---|---|---|---|
| `POST` | `/api/v1/accounts` | Create synthetic customer and account | `201` |
| `GET` | `/api/v1/accounts/{account_id}` | Get safe synthetic account metadata | `200` |
| `GET` | `/api/v1/accounts/{account_id}/balance` | Get current account balance | `200` |
| `POST` | `/api/v1/transactions/deposit` | Deposit synthetic funds | `201` |
| `POST` | `/api/v1/transactions/withdrawal` | Withdraw synthetic funds | `201` |
| `POST` | `/api/v1/transactions/transfer` | Atomic account-to-account transfer | `201` |
| `GET` | `/api/v1/transactions/{transaction_id}` | Get transaction & ledger entries | `200` |
| `GET` | `/health/live` | Process liveness | `200` |
| `GET` | `/health/ready` | Database connectivity readiness | `200` / `503` |
| `GET` | `/metrics` | Prometheus metrics | `200` |

## Standard Error Format

```json
{
  "error_code": "INSUFFICIENT_FUNDS",
  "message": "Insufficient available funds.",
  "correlation_id": "f4c9d3b8-..."
}
```
