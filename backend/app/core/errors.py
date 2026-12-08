import re

from fastapi import HTTPException, status


class ParallaxEvalException(HTTPException):
    def __init__(self, status_code: int, detail: str):
        super().__init__(status_code=status_code, detail=detail)


class ResourceNotFoundException(ParallaxEvalException):
    def __init__(self, resource_name: str, resource_id: str):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{resource_name} with id '{resource_id}' not found.",
        )


class ExperimentConflictException(ParallaxEvalException):
    def __init__(self, message: str):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=message,
        )


class LLMExecutionException(ParallaxEvalException):
    def __init__(self, message: str):
        super().__init__(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"LLM execution failed: {message}",
        )



_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|authorization|bearer|token|password|secret)\s*[:=]?\s*\S+"
)


def sanitize_error_text(text: object, limit: int = 300) -> str:
    """Bounded, redacted error detail safe to persist/return.

    Provider error bodies can embed endpoint URLs (whose path/query
    may carry tokens) and credential material; neither belongs in DB
    rows or API payloads. Control characters are dropped and the
    result is length-bounded.
    """
    message = _URL_RE.sub("[url]", str(text or ""))
    message = _SECRET_RE.sub(r"\1=[redacted]", message)
    message = "".join(
        ch if ch.isprintable() or ch in "\t\n\r" else " " for ch in message)
    return " ".join(message.split())[:limit]


def safe_error_message(exc: BaseException, limit: int = 300) -> str:
    """Bounded, redacted error text safe to persist/return.

    Provider/httpx errors can embed endpoint URLs (whose path/query may
    carry tokens) and credential material; neither belongs in DB rows
    or API payloads. Keep the exception class and a redacted summary.
    """
    message = sanitize_error_text(str(exc), limit=limit)
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__
