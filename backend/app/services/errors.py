"""Error types shared by external service clients."""

from __future__ import annotations


class ServiceError(Exception):
    """A request to an external service failed for a request-specific reason (4xx, bad data)."""

    def __init__(self, service: str, message: str, status: int | None = None) -> None:
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message
        self.status = status


class ServiceUnavailable(ServiceError):
    """The service is unreachable or erroring as a whole. Dependent work should pause, not fail."""


class AuthError(ServiceError):
    """Credentials rejected."""


class NotFound(ServiceError):
    pass
