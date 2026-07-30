from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from miniorm import Database, makemigrations, migrate
from models import Book


class MiniORMTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_directory.name) / "test.db"
        self.database = Database.get_default()
        self.database.configure(database_path)
        makemigrations([Book], database=self.database)
        migrate([Book], database=self.database)

    def tearDown(self) -> None:
        self.database.close()
        self.temporary_directory.cleanup()

    def test_crud_and_field_conversion(self) -> None:
        book = Book.objects.create(
            title="A Tiny ORM",
            author="Ada Example",
            page_count=120,
            is_published=True,
            details={"edition": 1},
        )

        loaded = Book.objects.get(pk=book.pk)
        self.assertEqual(loaded.title, "A Tiny ORM")
        self.assertTrue(loaded.is_published)
        self.assertEqual(loaded.details, {"edition": 1})
        self.assertIsNotNone(loaded.created_at)

        loaded.page_count = 144
        loaded.save()
        self.assertEqual(Book.objects.get(pk=book.pk).page_count, 144)

        self.assertEqual(loaded.delete(), 1)
        self.assertFalse(Book.objects.exists())

    def test_filters_ordering_and_bulk_delete(self) -> None:
        Book.objects.create(title="Short", author="A", page_count=50)
        Book.objects.create(title="Long Guide", author="B", page_count=300)
        Book.objects.create(title="Long Notes", author="C", page_count=200)

        books = Book.objects.filter(title__startswith="Long").order_by(
            "-page_count"
        )
        self.assertEqual([book.page_count for book in books], [300, 200])
        self.assertEqual(Book.objects.filter(page_count__gte=200).count(), 2)
        self.assertEqual(Book.objects.filter(id__in=[]).count(), 0)
        self.assertEqual(Book.objects.filter(page_count__lt=100).delete(), 1)

    def test_transaction_rolls_back(self) -> None:
        with self.assertRaises(RuntimeError):
            with self.database.transaction():
                Book.objects.create(title="Temporary", author="A")
                raise RuntimeError("force rollback")

        self.assertEqual(Book.objects.count(), 0)


if __name__ == "__main__":
    unittest.main()
