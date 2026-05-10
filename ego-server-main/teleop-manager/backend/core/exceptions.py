"""Domain exception hierarchy for the teleop platform."""


class DomainError(Exception):
    """Base for all domain exceptions."""

    def __init__(self, message: str, code: str = "DOMAIN_ERROR"):
        self.message = message
        self.code = code
        super().__init__(message)


class NotFoundError(DomainError):
    def __init__(self, entity: str, entity_id: str | None = None):
        msg = f"{entity} not found" + (f": {entity_id}" if entity_id else "")
        super().__init__(msg, code=f"{entity.upper()}_NOT_FOUND")


class ConflictError(DomainError):
    def __init__(self, message: str, code: str = "CONFLICT"):
        super().__init__(message, code)


class PermissionError(DomainError):
    def __init__(self, message: str = "Insufficient permissions", code: str = "FORBIDDEN"):
        super().__init__(message, code)


class ValidationError(DomainError):
    def __init__(self, message: str, code: str = "VALIDATION_ERROR"):
        super().__init__(message, code)
