"""Model manager implementation."""

from __future__ import annotations

from typing import Any, Generic, TypeVar, TYPE_CHECKING

if TYPE_CHECKING:
    from .model import Model
    from .queryset import QuerySet

M = TypeVar("M", bound="Model")


class Manager(Generic[M]):
    """Django-like entry point for model queries."""

    def __init__(self) -> None:
        self.model: type[M] | None = None

    def __get__(self, instance: Any, owner: type[M]) -> "Manager[M]":
        manager = self.__class__()
        manager.model = owner
        return manager

    def get_queryset(self) -> "QuerySet[M]":
        from .queryset import QuerySet

        if self.model is None:
            raise RuntimeError("Manager is not bound to a model")
        return QuerySet(self.model)

    def create(self, **kwargs: Any) -> M:
        instance = self.model(**kwargs)  # type: ignore[misc]
        instance.save()
        return instance

    def get(self, **kwargs: Any) -> M:
        return self.get_queryset().get(**kwargs)

    def filter(self, **kwargs: Any) -> "QuerySet[M]":
        return self.get_queryset().filter(**kwargs)

    def all(self) -> "QuerySet[M]":
        return self.get_queryset().all()

    def count(self) -> int:
        return self.get_queryset().count()

    def exists(self) -> bool:
        return self.get_queryset().exists()

    def first(self) -> M | None:
        return self.get_queryset().first()

    def last(self) -> M | None:
        return self.get_queryset().last()

    def delete(self) -> int:
        return self.get_queryset().delete()
