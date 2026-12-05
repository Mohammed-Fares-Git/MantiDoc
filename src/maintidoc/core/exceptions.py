"""Domain and security exception hierarchy for MaintiDoc."""

from __future__ import annotations


class MaintiDocError(Exception):
    """Base error for MaintiDoc."""


class AccessDeniedError(MaintiDocError):
    """Raised when user lacks permission for a resource or action."""


class QuotaExceededError(MaintiDocError):
    """Raised when user exceeds rate limit or daily quota."""


class BudgetExceededError(MaintiDocError):
    """Raised when agent exceeds MCP/LLM call or wall-clock budget."""


class ValidationFailureError(MaintiDocError):
    """Raised when structured output or citation verification fails."""


class InjectionDetectedError(MaintiDocError):
    """Raised when prompt injection attempts tool or policy bypass."""


class ApprovalInvalidError(MaintiDocError):
    """Raised when ticket approval token is missing, expired, reused, or content-mismatched."""


class DuplicateRequestError(MaintiDocError):
    """Raised or handled cleanly on idempotency collision."""


class SourceNotFoundError(MaintiDocError):
    """Raised when a requested document or source does not exist."""
