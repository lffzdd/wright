"""Common error hierarchy for domain, application, and infrastructure."""

from __future__ import annotations

import os
from typing import TypeVar

_Error = TypeVar("_Error", bound=BaseException)


class WrightError(Exception):
    """Base exception for all wright-specific errors."""


class DomainError(WrightError):
    """Raised when a domain rule or invariant is violated."""


class ApplicationError(WrightError):
    """Raised when an application use-case or workflow fails."""


class InfrastructureError(WrightError):
    """Raised when an external adapter, storage, or transport fails."""


class ConfigurationError(WrightError):
    """Raised when system or tool configuration is invalid."""


class ValidationError(DomainError):
    """Raised when input validation fails in domain models."""


class EntityNotFoundError(DomainError):
    """Raised when an entity requested from a repository cannot be found."""


def coded(error: _Error, code: str, **params: object) -> _Error:
    """Give an error the stable code under which interfaces explain it.

    The message stays the plain English text. ``code`` names an entry of the
    interface catalogs, which add the next step in the person's language.
    """
    error.display_code = code  # type: ignore[attr-defined]
    error.display_params = {name: str(value) for name, value in params.items()}  # type: ignore[attr-defined]
    return error


def storage_failure(error: BaseException) -> str:
    """Why something could not be stored, naming the directory rather than a temporary file in it."""
    if not isinstance(error, OSError) or not error.strerror:
        return f"{type(error).__name__}: {error}"
    return f"{error.strerror} ({os.path.dirname(str(error.filename))})" if error.filename else error.strerror


def error_display(error: BaseException | None) -> tuple[str, dict[str, str]]:
    """The code and parameters of ``error``, or of the error it was raised from."""
    while error is not None:
        code = getattr(error, "display_code", "")
        if code:
            return code, dict(getattr(error, "display_params", {}))
        error = error.__cause__
    return "", {}
