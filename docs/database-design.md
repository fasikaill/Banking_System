# Database Design (Phase 1)

Engine: PostgreSQL 16 (`NUMERIC(18, 2)` for money, `UUID` for primary/foreign keys, `TIMESTAMPTZ` for UTC timestamps).  
Migrations: Managed with Alembic (`banking-app/alembic/`).

## Tables

1. **`customers`**
   - `id` (`UUID`, PK)
   - `customer_number` (`VARCHAR(32)`, unique, indexed)
   - `full_name` (`VARCHAR(120)`)
   - `branch_id` (`VARCHAR(16)`, indexed)
   - `created_at` (`TIMESTAMPTZ`)

2. **`accounts`**
   - `id` (`UUID`, PK)
   - `account_number` (`VARCHAR(32)`, unique, indexed)
   - `customer_id` (`UUID`, FK -> `customers.id`, `ON DELETE RESTRICT`)
   - `branch_id` (`VARCHAR(16)`, indexed)
   - `currency` (`VARCHAR(3)`, check `length(currency) = 3`)
   - `balance` (`NUMERIC(18, 2)`, check `balance >= 0`)
   - `status` (`VARCHAR(20)`, check `status IN ('ACTIVE', 'FROZEN', 'CLOSED')`)
   - `created_at`, `updated_at` (`TIMESTAMPTZ`)

3. **`transactions`**
   - `id` (`UUID`, PK)
   - `transaction_type` (`VARCHAR(20)`, `DEPOSIT | WITHDRAWAL | TRANSFER`)
   - `status` (`VARCHAR(20)`, `COMPLETED | FAILED`)
   - `amount` (`NUMERIC(18, 2)`, check `amount > 0`)
   - `currency` (`VARCHAR(3)`)
   - `source_account_id`, `destination_account_id` (`UUID`, nullable FKs -> `accounts.id`)
   - `branch_id` (`VARCHAR(16)`, indexed)
   - `channel` (`VARCHAR(16)`, `BRANCH | ATM | POS | API`, indexed)
   - `idempotency_key` (`VARCHAR(128)`, unique, nullable)
   - `correlation_id` (`VARCHAR(64)`, indexed)
   - `failure_code`, `failure_message` (nullable)
   - `created_at`, `completed_at` (`TIMESTAMPTZ`)

4. **`ledger_entries`**
   - `id` (`UUID`, PK)
   - `transaction_id` (`UUID`, FK -> `transactions.id`)
   - `account_id` (`UUID`, FK -> `accounts.id`)
   - `entry_direction` (`VARCHAR(10)`, `DEBIT | CREDIT`)
   - `amount` (`NUMERIC(18, 2)`, check `amount > 0`)
   - `currency` (`VARCHAR(3)`)
   - `created_at` (`TIMESTAMPTZ`)

5. **`idempotency_records`**
   - `id` (`UUID`, PK)
   - `idempotency_key` (`VARCHAR(128)`, unique, indexed)
   - `operation` (`VARCHAR(32)`)
   - `request_hash` (`VARCHAR(64)`, SHA-256 of canonical request)
   - `response_status` (`INTEGER`)
   - `response_body` (`JSON`)
   - `transaction_id` (`UUID`, nullable FK -> `transactions.id`)
   - `created_at` (`TIMESTAMPTZ`)

## Financial Integrity Invariants

- Every opening balance (`> 0`), deposit, withdrawal, and transfer inserts matching `ledger_entries` within the same database transaction that updates `accounts.balance`.
- For every account, `SUM(CREDIT) - SUM(DEBIT) == accounts.balance`.
- Transfers lock involved accounts in ascending UUID order (`SELECT ... ORDER BY id FOR UPDATE`) to prevent deadlocks under concurrent opposite-direction transfers.
- Rejected operations (`INSUFFICIENT_FUNDS`, `ACCOUNT_INACTIVE`) roll back all balance changes first, and only then record an optional `FAILED` audit row in `transactions` with zero `ledger_entries`.
