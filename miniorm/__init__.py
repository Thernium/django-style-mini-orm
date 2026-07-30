"""A small, dependency-free ORM for SQLite."""

__version__ = "1.0.0"

from .engine import Database
from .exceptions import DatabaseError, DoesNotExist, MultipleObjectsReturned
from .fields import (
    BigIntegerField,
    BooleanField,
    CharField,
    DateTimeField,
    Field,
    FloatField,
    ForeignKey,
    IntegerField,
    JSONField,
    TextField,
)
from .manager import Manager
from .migrations import makemigrations, migrate
from .model import Model
from .queryset import QuerySet

__all__ = [
    "Database",
    "DatabaseError",
    "DoesNotExist",
    "MultipleObjectsReturned",
    "Field",
    "IntegerField",
    "BigIntegerField",
    "FloatField",
    "BooleanField",
    "CharField",
    "TextField",
    "JSONField",
    "DateTimeField",
    "ForeignKey",
    "Manager",
    "Model",
    "QuerySet",
    "makemigrations",
    "migrate",
    "__version__",
]
