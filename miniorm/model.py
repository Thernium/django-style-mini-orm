"""Model base class and metadata collection."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
from typing import Any, ClassVar

from .engine import Database
from .exceptions import DoesNotExist, MultipleObjectsReturned
from .fields import DateTimeField, Field, ForeignKey, IntegerField, NOT_PROVIDED
from .manager import Manager
from .utils import quote_identifier


MODEL_REGISTRY: list[type["Model"]] = []


class Options:
    """Metadata attached to every model as ``_meta``."""

    def __init__(
        self,
        model: type["Model"],
        fields: OrderedDict[str, Field],
        table_name: str,
        abstract: bool,
    ) -> None:
        self.model = model
        self.fields = fields
        self.table_name = table_name
        self.abstract = abstract
        self.database = Database.get_default()

        primary_keys = [field for field in fields.values() if field.primary_key]
        if len(primary_keys) != 1:
            raise TypeError(
                f"{model.__name__} must define exactly one primary key"
            )
        self.pk = primary_keys[0]

    def get_field(self, name: str) -> Field:
        if name == "pk":
            return self.pk
        try:
            return self.fields[name]
        except KeyError as exc:
            raise ValueError(
                f"{self.model.__name__} has no field named {name!r}"
            ) from exc


class ModelBase(type):
    """Collect field objects and construct model metadata."""

    def __new__(
        mcls,
        name: str,
        bases: tuple[type, ...],
        attrs: dict[str, Any],
    ) -> type["Model"]:
        meta_class = attrs.pop("Meta", None)

        inherited: OrderedDict[str, Field] = OrderedDict()
        for base in bases:
            base_meta = getattr(base, "_meta", None)
            if base_meta is not None:
                for field_name, field in base_meta.fields.items():
                    inherited[field_name] = field.clone()

        declared = [
            (key, value)
            for key, value in list(attrs.items())
            if isinstance(value, Field)
        ]
        for key, _ in declared:
            attrs.pop(key)

        declared.sort(key=lambda item: item[1].creation_counter)
        inherited.update(declared)

        abstract = bool(getattr(meta_class, "abstract", False))
        cls = super().__new__(mcls, name, bases, attrs)

        if name == "Model":
            abstract = True

        if not abstract and not any(field.primary_key for field in inherited.values()):
            auto_id = IntegerField(primary_key=True, auto_increment=True)
            inherited = OrderedDict([("id", auto_id), *inherited.items()])

        table_name = getattr(meta_class, "db_table", None)
        if not table_name:
            module_parts = cls.__module__.split(".")
            app_label = module_parts[-2] if len(module_parts) >= 2 else "app"
            table_name = f"{app_label}_{name.lower()}"

        for field_name, field in inherited.items():
            field.contribute_to_class(cls, field_name)

        if inherited:
            cls._meta = Options(cls, inherited, table_name, abstract)

        if not hasattr(cls, "objects"):
            cls.objects = Manager()

        cls.DoesNotExist = type(
            f"{name}DoesNotExist",
            (DoesNotExist,),
            {},
        )
        cls.MultipleObjectsReturned = type(
            f"{name}MultipleObjectsReturned",
            (MultipleObjectsReturned,),
            {},
        )

        for field_name, field in inherited.items():
            setattr(cls, field_name, mcls._make_field_property(field))
            if isinstance(field, ForeignKey):
                setattr(cls, f"{field_name}_id", mcls._make_fk_id_property(field))

        if not abstract:
            MODEL_REGISTRY.append(cls)

        return cls

    @staticmethod
    def _make_field_property(field: Field) -> property:
        def getter(instance: "Model") -> Any:
            if isinstance(field, ForeignKey):
                raw_id = instance._data.get(field.name)
                if raw_id is None:
                    return None
                cache_key = f"_{field.name}_cache"
                cached = instance.__dict__.get(cache_key)
                if cached is not None and cached.pk == raw_id:
                    return cached
                related = field.related_model.objects.get(pk=raw_id)
                instance.__dict__[cache_key] = related
                return related
            return instance._data.get(field.name)

        def setter(instance: "Model", value: Any) -> None:
            if isinstance(field, ForeignKey):
                raw_id = field.to_database(value)
                instance._data[field.name] = raw_id
                cache_key = f"_{field.name}_cache"
                if hasattr(value, "_meta"):
                    instance.__dict__[cache_key] = value
                else:
                    instance.__dict__.pop(cache_key, None)
            else:
                instance._data[field.name] = value

        return property(getter, setter)

    @staticmethod
    def _make_fk_id_property(field: ForeignKey) -> property:
        def getter(instance: "Model") -> Any:
            return instance._data.get(field.name)

        def setter(instance: "Model", value: Any) -> None:
            instance._data[field.name] = value
            instance.__dict__.pop(f"_{field.name}_cache", None)

        return property(getter, setter)


class Model(metaclass=ModelBase):
    """Base class for all Mini ORM models."""

    objects: ClassVar[Manager[Any]]

    class Meta:
        abstract = True

    def __init__(self, **kwargs: Any) -> None:
        self._data: dict[str, Any] = {}
        self._state_adding = True

        unknown = set(kwargs) - set(self._meta.fields) - {
            f"{name}_id"
            for name, field in self._meta.fields.items()
            if isinstance(field, ForeignKey)
        }
        if unknown:
            names = ", ".join(sorted(unknown))
            raise TypeError(f"Unexpected field(s): {names}")

        for name, field in self._meta.fields.items():
            if name in kwargs:
                value = kwargs[name]
            elif isinstance(field, ForeignKey) and f"{name}_id" in kwargs:
                value = kwargs[f"{name}_id"]
            elif field.has_default:
                value = field.get_default()
            elif isinstance(field, DateTimeField) and field.auto_now_add:
                value = datetime.now().astimezone()
            else:
                value = None
            setattr(self, name, value)

    @property
    def pk(self) -> Any:
        return self._data.get(self._meta.pk.name)

    @pk.setter
    def pk(self, value: Any) -> None:
        self._data[self._meta.pk.name] = value

    def save(self) -> None:
        """Insert a new record or update the existing record."""
        self._prepare_for_save()
        db = self._meta.database
        table = quote_identifier(self._meta.table_name)
        pk_field = self._meta.pk

        if self._state_adding:
            insert_fields = [
                field
                for field in self._meta.fields.values()
                if not (
                    field.primary_key
                    and isinstance(field, IntegerField)
                    and field.auto_increment
                    and self.pk is None
                )
            ]
            columns = ", ".join(
                quote_identifier(field.column_name) for field in insert_fields
            )
            placeholders = ", ".join("?" for _ in insert_fields)
            values = [
                field.to_database(self._data[field.name])
                for field in insert_fields
            ]

            sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
            cursor = db.execute(sql, values)
            if (
                isinstance(pk_field, IntegerField)
                and pk_field.auto_increment
                and self.pk is None
            ):
                self.pk = cursor.lastrowid
            self._state_adding = False
            return

        update_fields = [
            field for field in self._meta.fields.values() if not field.primary_key
        ]
        assignments = ", ".join(
            f"{quote_identifier(field.column_name)} = ?"
            for field in update_fields
        )
        values = [
            field.to_database(self._data[field.name])
            for field in update_fields
        ]
        values.append(pk_field.to_database(self.pk))

        sql = (
            f"UPDATE {table} SET {assignments} "
            f"WHERE {quote_identifier(pk_field.column_name)} = ?"
        )
        db.execute(sql, values)

    def delete(self) -> int:
        """Delete this record from the database."""
        if self.pk is None:
            return 0
        db = self._meta.database
        sql = (
            f"DELETE FROM {quote_identifier(self._meta.table_name)} "
            f"WHERE {quote_identifier(self._meta.pk.column_name)} = ?"
        )
        cursor = db.execute(sql, [self.pk])
        deleted = max(cursor.rowcount, 0)
        if deleted:
            self._state_adding = True
            self.pk = None
        return deleted

    def _prepare_for_save(self) -> None:
        for field in self._meta.fields.values():
            value = self._data.get(field.name)
            if value is None and isinstance(field, DateTimeField) and field.auto_now_add:
                value = datetime.now().astimezone()
                self._data[field.name] = value
            if value is None and not field.null and not (
                field.primary_key
                and isinstance(field, IntegerField)
                and field.auto_increment
            ):
                raise ValueError(f"{field.name} cannot be NULL")
            if value is not None:
                field.to_database(value)

    @classmethod
    def _from_row(cls, row: Any) -> "Model":
        values: dict[str, Any] = {}
        for name, field in cls._meta.fields.items():
            values[name] = field.from_database(row[field.column_name])
        instance = cls(**values)
        instance._state_adding = False
        return instance

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} pk={self.pk!r}>"
