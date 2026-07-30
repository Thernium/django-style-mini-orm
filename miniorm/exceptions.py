"""ORM-specific exceptions."""


class ORMError(Exception):
    """Base exception for Mini ORM."""


class DoesNotExist(ORMError):
    """Raised when a query expected one object but found none."""


class MultipleObjectsReturned(ORMError):
    """Raised when a query expected one object but found several."""


class DatabaseError(ORMError):
    """Raised when the SQLite backend reports an error."""
