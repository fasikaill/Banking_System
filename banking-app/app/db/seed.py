"""Deterministic synthetic data seed script for lab simulations."""

import argparse
import logging
import random
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal, wait_for_database
from app.logging.json_logger import configure_logging
from app.models.account import Account
from app.models.customer import Customer
from app.models.ledger_entry import LedgerEntry
from app.models.transaction import Transaction

logger = logging.getLogger(__name__)

SYNTHETIC_BRANCHES = ("BR-01", "BR-02", "BR-03", "BR-04", "BR-05")


def seed_synthetic_accounts(
    session: Session,
    *,
    count: int = 500,
    random_seed: int = 20261205,
    currency: str = "ETB",
) -> int:
    """Create deterministic synthetic customers, accounts, and opening ledger entries.

    Safe to rerun: skips existing seeded customer/account numbers and returns the
    number of newly created accounts.
    """
    if count < 1:
        raise ValueError("count must be >= 1")

    rng = random.Random(random_seed)
    expected_customer_numbers = [f"CUST-LAB-{i:06d}" for i in range(1, count + 1)]
    existing_customers = set(
        session.scalars(
            select(Customer.customer_number).where(
                Customer.customer_number.in_(expected_customer_numbers)
            )
        ).all()
    )

    created = 0
    now = datetime.now(timezone.utc)
    customers_batch: list[Customer] = []
    accounts_batch: list[Account] = []
    tx_batch: list[Transaction] = []
    ledger_batch: list[LedgerEntry] = []

    for idx in range(1, count + 1):
        # Advance RNG deterministically for every index regardless of skip state.
        branch_id = SYNTHETIC_BRANCHES[(idx - 1) % len(SYNTHETIC_BRANCHES)]
        cents = rng.randint(50_000, 2_500_000)
        initial_balance = (Decimal(cents) / Decimal("100")).quantize(Decimal("0.01"))

        customer_number = f"CUST-LAB-{idx:06d}"
        if customer_number in existing_customers:
            continue

        account_number = f"ACC-LAB-{idx:06d}"
        customer = Customer(
            id=uuid.uuid4(),
            customer_number=customer_number,
            full_name=f"Synthetic Customer {idx:04d}",
            branch_id=branch_id,
            created_at=now,
        )
        account = Account(
            id=uuid.uuid4(),
            account_number=account_number,
            customer_id=customer.id,
            branch_id=branch_id,
            currency=currency,
            balance=initial_balance,
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
        customers_batch.append(customer)
        accounts_batch.append(account)

        if initial_balance > Decimal("0.00"):
            tx = Transaction(
                id=uuid.uuid4(),
                transaction_type="DEPOSIT",
                status="COMPLETED",
                amount=initial_balance,
                currency=currency,
                source_account_id=None,
                destination_account_id=account.id,
                branch_id=branch_id,
                channel="BRANCH",
                idempotency_key=f"seed-opening-{account_number}",
                correlation_id=f"seed-{random_seed}-{idx:06d}",
                created_at=now,
                completed_at=now,
            )
            ledger = LedgerEntry(
                id=uuid.uuid4(),
                transaction_id=tx.id,
                account_id=account.id,
                entry_direction="CREDIT",
                amount=initial_balance,
                currency=currency,
                created_at=now,
            )
            tx_batch.append(tx)
            ledger_batch.append(ledger)

        created += 1

    if customers_batch:
        session.add_all(customers_batch)
        session.flush()
        session.add_all(accounts_batch)
        session.flush()
        session.add_all(tx_batch)
        session.flush()
        session.add_all(ledger_batch)

    session.commit()
    return created


def main() -> None:
    """CLI entrypoint for seeding synthetic lab accounts."""
    settings = get_settings()
    configure_logging(
        service_name=settings.app_name,
        environment=settings.app_env,
        log_level=settings.log_level,
    )

    parser = argparse.ArgumentParser(description="Seed synthetic banking lab accounts.")
    parser.add_argument("--count", type=int, default=settings.seed_account_count)
    parser.add_argument("--seed", type=int, default=settings.seed_random_seed)
    args = parser.parse_args()

    wait_for_database()
    with SessionLocal() as session:
        created = seed_synthetic_accounts(
            session,
            count=args.count,
            random_seed=args.seed,
            currency=settings.default_currency,
        )
    if created == 0:
        logger.info(
            f"Seed already applied: {args.count} synthetic seed accounts already exist. "
            "No changes made.",
            extra={"status": "skipped"},
        )
    else:
        logger.info(
            f"Seeded {created} synthetic accounts (target={args.count}, seed={args.seed}).",
            extra={"status": "completed"},
        )


if __name__ == "__main__":
    main()
