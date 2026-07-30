"""Composable QuerySet implementation."""

from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field
from typing import Any, Generic, Iterator, Sequence, TypeVar, TYPE_CHECKING

from .exceptions import DoesNotExist, MultipleObjectsReturned
from .fields import ForeignKey
from .utils import quote_identifier

if TYPE_CHECKING:
    from .model import Model

M = TypeVar("M", bound="Model")
SUPPORTED_LOOKUPS = {
    "exact",
    "gt",
    "gte",
    "lt",
    "lte",
    "contains",
    "startswith",
    "endswith",
    "in",
}


@dataclass
class QuerySet(Generic[M]):
    model: type[M]
    _where: list[str] = dataclass_field(default_factory=list)
    _params: list[Any] = dataclass_field(default_factory=list)
    _ordering: list[str] = dataclass_field(default_factory=list)
    _result_cache: list[M] | None = None

    def _clone(self) -> "QuerySet[M]":
        return QuerySet(
            model=self.model,
            _where=list(self._where),
            _params=list(self._params),
            _ordering=list(self._ordering),
        )

    def all(self) -> "QuerySet[M]":
        return self._clone()

    def filter(self, **kwargs: Any) -> "QuerySet[M]":
        clone = self._clone()
        for expression, value in kwargs.items():
            field_name, lookup = self._split_lookup(expression)
            model_field = self.model._meta.get_field(field_name)
            column = quote_identifier(model_field.column_name)

            if isinstance(model_field, ForeignKey):
                value = model_field.to_database(value)

            clause, params = self._build_lookup(column, lookup, value, model_field)
            clone._where.append(clause)
            clone._params.extend(params)
        return clone

    def get(self, **kwargs: Any) -> M:
        queryset = self.filter(**kwargs) if kwargs else self
        objects = queryset._evaluate(limit=2)
        if not objects:
            raise self.model.DoesNotExist(
                f"{self.model.__name__} matching query does not exist"
            )
        if len(objects) > 1:
            raise self.model.MultipleObjectsReturned(
                f"get() returned more than one {self.model.__name__}"
            )
        return objects[0]

    def order_by(self, *fields: str) -> "QuerySet[M]":
        clone = self._clone()
        clone._ordering = []
        for item in fields:
            descending = item.startswith("-")
            name = item[1:] if descending else item
            model_field = self.model._meta.get_field(name)
            direction = "DESC" if descending else "ASC"
            clone._ordering.append(
                f"{quote_identifier(model_field.column_name)} {direction}"
            )
        return clone

    def first(self) -> M | None:
        ordering = self if self._ordering else self.order_by(self.model._meta.pk.name)
        objects = ordering._evaluate(limit=1)
        return objects[0] if objects else None

    def last(self) -> M | None:
        if self._ordering:
            reversed_order = self._clone()
            reversed_order._ordering = [
                item.replace(" ASC", " __TMP__")
                .replace(" DESC", " ASC")
                .replace(" __TMP__", " DESC")
                for item in self._ordering
            ]
            objects = reversed_order._evaluate(limit=1)
        else:
            objects = self.order_by(f"-{self.model._meta.pk.name}")._evaluate(limit=1)
        return objects[0] if objects else None

    def count(self) -> int:
        sql = (
            f"SELECT COUNT(*) AS total FROM "
            f"{quote_identifier(self.model._meta.table_name)}"
        )
        sql += self._where_sql()
        row = self.model._meta.database.fetchone(sql, self._params)
        return int(row["total"]) if row else 0

    def exists(self) -> bool:
        sql = (
            f"SELECT 1 FROM {quote_identifier(self.model._meta.table_name)}"
            f"{self._where_sql()} LIMIT 1"
        )
        return self.model._meta.database.fetchone(sql, self._params) is not None

    def delete(self) -> int:
        sql = (
            f"DELETE FROM {quote_identifier(self.model._meta.table_name)}"
            f"{self._where_sql()}"
        )
        cursor = self.model._meta.database.execute(sql, self._params)
        self._result_cache = None
        return max(cursor.rowcount, 0)

    def _split_lookup(self, expression: str) -> tuple[str, str]:
        parts = expression.rsplit("__", 1)
        if len(parts) == 2 and parts[1] in SUPPORTED_LOOKUPS:
            return parts[0], parts[1]
        return expression, "exact"

    def _build_lookup(
        self,
        column: str,
        lookup: str,
        value: Any,
        model_field: Any,
    ) -> tuple[str, list[Any]]:
        if lookup == "exact":
            if value is None:
                return f"{column} IS NULL", []
            return f"{column} = ?", [model_field.to_database(value)]
        if lookup in {"gt", "gte", "lt", "lte"}:
            operator = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[lookup]
            return f"{column} {operator} ?", [model_field.to_database(value)]
        if lookup in {"contains", "startswith", "endswith"}:
            text = str(value).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            if lookup == "contains":
                text = f"%{text}%"
            elif lookup == "startswith":
                text = f"{text}%"
            else:
                text = f"%{text}"
            return f"{column} LIKE ? ESCAPE '\\'", [text]
        if lookup == "in":
            values = list(value)
            if not values:
                return "0 = 1", []
            placeholders = ", ".join("?" for _ in values)
            return (
                f"{column} IN ({placeholders})",
                [model_field.to_database(item) for item in values],
            )
        raise ValueError(f"Unsupported lookup: {lookup}")

    def _where_sql(self) -> str:
        if not self._where:
            return ""
        return " WHERE " + " AND ".join(self._where)

    def _select_sql(self, *, limit: int | None = None) -> tuple[str, Sequence[Any]]:
        columns = ", ".join(
            quote_identifier(field.column_name)
            for field in self.model._meta.fields.values()
        )
        sql = (
            f"SELECT {columns} FROM "
            f"{quote_identifier(self.model._meta.table_name)}"
            f"{self._where_sql()}"
        )
        if self._ordering:
            sql += " ORDER BY " + ", ".join(self._ordering)
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        return sql, self._params

    def _evaluate(self, *, limit: int | None = None) -> list[M]:
        if limit is None and self._result_cache is not None:
            return self._result_cache

        sql, params = self._select_sql(limit=limit)
        rows = self.model._meta.database.fetchall(sql, params)
        objects = [self.model._from_row(row) for row in rows]

        if limit is None:
            self._result_cache = objects
        return objects

    def __iter__(self) -> Iterator[M]:
        return iter(self._evaluate())

    def __len__(self) -> int:
        return len(self._evaluate())

    def __getitem__(self, index: int | slice) -> M | list[M]:
        return self._evaluate()[index]

    def __repr__(self) -> str:
        return repr(self._evaluate())
