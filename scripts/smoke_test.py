"""Smoke test script against a running Banking API instance."""

import argparse
import sys
import uuid

import httpx


def run_smoke_test(base_url: str) -> None:
    base = base_url.rstrip("/")
    with httpx.Client(base_url=base, timeout=10.0) as client:
        live = client.get("/health/live")
        live.raise_for_status()
        ready = client.get("/health/ready")
        ready.raise_for_status()

        a1 = client.post(
            "/api/v1/accounts",
            json={"full_name": "Smoke Sender", "branch_id": "BR-01", "initial_balance": "1000.00"},
        )
        a1.raise_for_status()
        a1_id = a1.json()["account_id"]

        a2 = client.post(
            "/api/v1/accounts",
            json={"full_name": "Smoke Receiver", "branch_id": "BR-02", "initial_balance": "200.00"},
        )
        a2.raise_for_status()
        a2_id = a2.json()["account_id"]

        idem_key = f"smoke-{uuid.uuid4()}"
        tx_payload = {
            "source_account_id": a1_id,
            "destination_account_id": a2_id,
            "amount": "150.00",
            "branch_id": "BR-01",
            "channel": "API",
        }
        t1 = client.post(
            "/api/v1/transactions/transfer",
            json=tx_payload,
            headers={"Idempotency-Key": idem_key, "X-Correlation-ID": "smoke-corr-1"},
        )
        t1.raise_for_status()
        t2 = client.post(
            "/api/v1/transactions/transfer",
            json=tx_payload,
            headers={"Idempotency-Key": idem_key, "X-Correlation-ID": "smoke-corr-2"},
        )
        t2.raise_for_status()
        assert t1.json()["transaction_id"] == t2.json()["transaction_id"]

        b1 = client.get(f"/api/v1/accounts/{a1_id}/balance").json()["balance"]
        b2 = client.get(f"/api/v1/accounts/{a2_id}/balance").json()["balance"]
        assert b1 == "850.00", f"Expected 850.00, got {b1}"
        assert b2 == "350.00", f"Expected 350.00, got {b2}"

        metrics = client.get("/metrics")
        metrics.raise_for_status()
        assert "banking_transactions_total" in metrics.text

    print("Smoke test PASSED against", base)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run smoke test against Banking API.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    try:
        run_smoke_test(args.base_url)
    except (httpx.HTTPError, AssertionError, ValueError) as exc:
        print(f"Smoke test FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
