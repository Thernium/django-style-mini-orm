"""Django-inspired model fields for SQLite."""

from __future__ import annotations

import json
from copy import copy
from datetime import datetime
from typing import Any, Callable, TYPE_CHECKING

from .utils import import_string, quote_identifier

if TYPE_CHECKING:
    from .model import Model

NOT_PROVIDED = object()


class Field:
    """Base model field."""

    sql_type = "TEXT"
    _creation_counter = 0

    def __init__(
        self,
        *,
        null: bool = False,
        default: Any = NOT_PROVIDED,
        unique: bool = False,
        primary_key: bool = False,
    ) -> None:
        self.null = null
        self.default = default
        self.unique = unique
        self.primary_key = primary_key
        self.name = ""
        self.column_name = ""
        self.model: type[Model] | None = None
        self.creation_counter = Field._creation_counter
        Field._creation_counter += 1

    def clone(self) -> "Field":
        return copy(self)

    def contribute_to_class(self, model: type[Model], name: str) -> None:
        self.model = model
        self.name = name
        self.column_name = name

    @property
    def has_default(self) -> bool:
        return self.default is not NOT_PROVIDED

    def get_default(self) -> Any:
        if not self.has_default:
            return None
        return self.default() if callable(self.default) else self.default

    def to_database(self, value: Any) -> Any:
        return value

    def from_database(self, value: Any) -> Any:
        return value

    def get_sql_type(self) -> str:
        return self.sql_type

    def column_definition(self, *, include_references: bool = True) -> str:
        parts = [quote_identifier(self.column_name), self.get_sql_type()]

        if self.primary_key:
            parts.append("PRIMARY KEY")
        if not self.null and not self.primary_key:
            parts.append("NOT NULL")
        if self.unique and not self.primary_key:
            parts.append("UNIQUE")

        if self.has_default and not callable(self.default):
            default = self.to_database(self.default)
            if default is None:
                parts.append("DEFAULT NULL")
            elif isinstance(default, str):
                escaped = default.replace("'", "''")
                parts.append(f"DEFAULT '{escaped}'")
            elif isinstance(default, bool):
                parts.append(f"DEFAULT {int(default)}")
            else:
                parts.append(f"DEFAULT {default}")

        return " ".join(parts)

    def deconstruct(self) -> dict[str, Any]:
        default: Any
        if self.default is NOT_PROVIDED:
            default = {"provided": False}
        elif callable(self.default):
            default = {
                "provided": True,
                "callable": f"{self.default.__module__}.{self.default.__qualname__}",
            }
        else:
            value = self.to_database(self.default)
            default = {"provided": True, "value": value}

        return {
            "type": self.__class__.__name__,
            "column": self.column_name,
            "null": self.null,
            "unique": self.unique,
            "primary_key": self.primary_key,
            "default": default,
        }


class IntegerField(Field):
    sql_type = "INTEGER"

    def __init__(self, **kwargs: Any) -> None:
        self.auto_increment = bool(kwargs.pop("auto_increment", False))
        super().__init__(**kwargs)

    def column_definition(self, *, include_references: bool = True) -> str:
        if self.primary_key and self.auto_increment:
            return f'{quote_identifier(self.column_name)} INTEGER PRIMARY KEY AUTOINCREMENT'
        return super().column_definition(include_references=include_references)

    def deconstruct(self) -> dict[str, Any]:
        data = super().deconstruct()
        data["auto_increment"] = self.auto_increment
        return data


class BigIntegerField(IntegerField):
    """SQLite stores regular and big integers using INTEGER affinity."""


class FloatField(Field):
    sql_type = "REAL"


class BooleanField(Field):
    sql_type = "INTEGER"

    def to_database(self, value: Any) -> int | None:
        if value is None:
            return None
        return int(bool(value))

    def from_database(self, value: Any) -> bool | None:
        if value is None:
            return None
        return bool(value)


class CharField(Field):
    sql_type = "TEXT"

    def __init__(self, *, max_length: int, **kwargs: Any) -> None:
        if max_length <= 0:
            raise ValueError("max_length must be positive")
        self.max_length = max_length
        super().__init__(**kwargs)

    def to_database(self, value: Any) -> str | None:
        if value is None:
            return None
        value = str(value)
        if len(value) > self.max_length:
            raise ValueError(
                f"{self.name} exceeds max_length={self.max_length}"
            )
        return value

    def deconstruct(self) -> dict[str, Any]:
        data = super().deconstruct()
        data["max_length"] = self.max_length
        return data


class TextField(Field):
    sql_type = "TEXT"

    def to_database(self, value: Any) -> str | None:
        return None if value is None else str(value)


class DateTimeField(Field):
    sql_type = "TEXT"

    def __init__(
        self,
        *,
        auto_now_add: bool = False,
        **kwargs: Any,
    ) -> None:
        self.auto_now_add = auto_now_add
        super().__init__(**kwargs)

    def to_database(self, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError(f"{self.name} must be a datetime")
        return value.isoformat()

    def from_database(self, value: Any) -> datetime | None:
        if value is None or isinstance(value, datetime):
            return value
        return datetime.fromisoformat(str(value))

    def deconstruct(self) -> dict[str, Any]:
        data = super().deconstruct()
        data["auto_now_add"] = self.auto_now_add
        return data


class ForeignKey(Field):
    """A many-to-one relation stored as ``<field>_id``."""

    sql_type = "INTEGER"

    def __init__(
        self,
        to: type[Model] | str,
        *,
        on_delete: str = "CASCADE",
        related_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        on_delete = on_delete.upper()
        if on_delete not in {"CASCADE", "RESTRICT", "SET NULL", "NO ACTION"}:
            raise ValueError(f"Unsupported on_delete action: {on_delete}")
        if on_delete == "SET NULL":
            kwargs["null"] = True

        self.to = to
        self.on_delete = on_delete
        self.related_name = related_name
        super().__init__(**kwargs)

    def contribute_to_class(self, model: type[Model], name: str) -> None:
        super().contribute_to_class(model, name)
        self.column_name = f"{name}_id"

    @property
    def related_model(self) -> type[Model]:
        if isinstance(self.to, str):
            resolved = import_string(self.to)
            self.to = resolved
        return self.to

    def to_database(self, value: Any) -> Any:
        if value is None:
            return None
        if hasattr(value, "_meta"):
            pk = value.pk
            if pk is None:
                raise ValueError(
                    f"Cannot assign unsaved {value.__class__.__name__} to {self.name}"
                )
            return pk
        return value

    def column_definition(self, *, include_references: bool = True) -> str:
        definition = super().column_definition(
            include_references=include_references
        )
        if include_references:
            related = self.related_model
            definition += (
                f" REFERENCES {quote_identifier(related._meta.table_name)}"
                f" ({quote_identifier(related._meta.pk.column_name)})"
                f" ON DELETE {self.on_delete}"
            )
        return definition

    def deconstruct(self) -> dict[str, Any]:
        data = super().deconstruct()
        if isinstance(self.to, str):
            target = self.to
        else:
            target = f"{self.to.__module__}.{self.to.__qualname__}"
        data.update(
            {
                "to": target,
                "on_delete": self.on_delete,
                "related_name": self.related_name,
            }
        )
        return data


class JSONField(Field):
    """Store Python JSON-compatible values as SQLite TEXT."""

    sql_type = "TEXT"

    def to_database(self, value: Any) -> str | None:
        if value is None:
            return None

        try:
            return json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{self.name} must contain a JSON-serializable value"
            ) from exc

    def from_database(self, value: Any) -> Any:
        if value is None:
            return None

        if not isinstance(value, str):
            return value

        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid JSON stored in field {self.name}"
            ) from exc

