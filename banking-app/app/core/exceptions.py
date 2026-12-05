"""Domain and API exception types with safe error codes."""


class BankingError(Exception):
    """Base domain exception mapped to structured HTTP error responses."""

    def __init__(
        self,
        *,
        status_code: int,
        error_code: str,
        message: str,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message


class AccountNotFoundError(BankingError):
    def __init__(self, message: str = "Account not found.") -> None:
        super().__init__(
            status_code=404,
            error_code="ACCOUNT_NOT_FOUND",
            message=message,
        )


class TransactionNotFoundError(BankingError):
    def __init__(self, message: str = "Transaction not found.") -> None:
        super().__init__(
            status_code=404,
            error_code="TRANSACTION_NOT_FOUND",
            message=message,
        )


class DuplicateResourceError(BankingError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(
            status_code=409,
            error_code=error_code,
            message=message,
        )


class InsufficientFundsError(BankingError):
    def __init__(self, message: str = "Insufficient available funds.") -> None:
        super().__init__(
            status_code=409,
            error_code="INSUFFICIENT_FUNDS",
            message=message,
        )


class AccountInactiveError(BankingError):
    def __init__(self, message: str = "Account is not active.") -> None:
        super().__init__(
            status_code=409,
            error_code="ACCOUNT_INACTIVE",
            message=message,
        )


class IdempotencyConflictError(BankingError):
    def __init__(
        self,
        message: str = "Idempotency key was already used with a different request payload.",
    ) -> None:
        super().__init__(
            status_code=409,
            error_code="IDEMPOTENCY_KEY_CONFLICT",
            message=message,
        )


class ValidationDomainError(BankingError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(
            status_code=422,
            error_code=error_code,
            message=message,
        )
