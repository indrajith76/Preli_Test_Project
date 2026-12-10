"""HTTP error definitions and exceptions for Night Watch."""

from __future__ import annotations


class ApiError(Exception):
    """Structured API error mapped directly to HTTP status and {"error": code}."""

    def __init__(self, status_code: int, error_code: str, detail: str = "") -> None:
        super().__init__(detail or error_code)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail

    def to_response(self) -> tuple[dict[str, str], int]:
        return {"error": self.error_code}, self.status_code


class MalformedJsonError(ApiError):
    def __init__(self, detail: str = "Malformed JSON body") -> None:
        super().__init__(400, "MALFORMED_JSON", detail)


class MissingFieldError(ApiError):
    def __init__(self, detail: str = "Missing required field") -> None:
        super().__init__(400, "MISSING_FIELD", detail)


class InvalidFieldError(ApiError):
    def __init__(self, detail: str = "Invalid field value or type") -> None:
        super().__init__(400, "INVALID_FIELD", detail)


class UnknownTypeError(ApiError):
    def __init__(self, detail: str = "Unknown event type") -> None:
        super().__init__(400, "UNKNOWN_TYPE", detail)


class UnknownSessionError(ApiError):
    def __init__(self, detail: str = "Unknown session_id") -> None:
        super().__init__(400, "UNKNOWN_SESSION", detail)


class UnknownAccountError(ApiError):
    def __init__(self, detail: str = "Unknown account_id") -> None:
        super().__init__(400, "UNKNOWN_ACCOUNT", detail)


class PayloadMismatchError(ApiError):
    def __init__(self, detail: str = "Payload mismatch for existing seq") -> None:
        super().__init__(409, "PAYLOAD_MISMATCH", detail)


class StaleSeqError(ApiError):
    def __init__(self, detail: str = "Sequence slot already abandoned") -> None:
        super().__init__(409, "STALE_SEQ", detail)


class CompilationFailedError(ApiError):
    def __init__(self, detail: str = "Rule compilation failed") -> None:
        super().__init__(422, "COMPILATION_FAILED", detail)
