"""Example application model.

Replace this model or add your own models here, then run ``python manage_db.py``.
"""

from miniorm import (
    BooleanField,
    CharField,
    DateTimeField,
    IntegerField,
    JSONField,
    Model,
)
from miniorm.utils import utcnow


class Book(Model):
    """A small learning example that demonstrates common field types."""

    id = IntegerField(primary_key=True, auto_increment=True)
    title = CharField(max_length=200)
    author = CharField(max_length=120)
    page_count = IntegerField(default=0)
    is_published = BooleanField(default=False)
    details = JSONField(null=True)
    created_at = DateTimeField(default=utcnow)

    class Meta:
        db_table = "books"

    def __str__(self) -> str:
        return f"{self.title} by {self.author}"


__all__ = ["Book"]
