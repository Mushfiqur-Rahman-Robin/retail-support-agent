"""Typed domain exceptions raised at the boundary that owns them (error-handling skill).

Every exception carries a stable, user safe context: no secrets, no raw
credentials, nothing about other tenants or customers.
"""


class DomainError(Exception):
    """Base class for all typed domain exceptions."""

    def __init__(self, message: str) -> None:
        """Store the safe, stable message for boundary translation."""
        super().__init__(message)
        self.message = message


class InvalidPhoneError(DomainError):
    """A phone number is not a valid Bangladeshi mobile number in any accepted format.

    Raised by normalization and mapped to a stable 4xx code at the intake
    boundary (EC-M-08): normalization failures never create an identity.
    """


class PolicyTenantNotFoundError(DomainError):
    """Policy operation named a tenant that does not exist."""
