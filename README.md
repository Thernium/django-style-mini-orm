# Mini ORM

## Why I built this

I needed a simple ORM for one of my projects, and I wanted its usage to feel
like Django. I usually work with Django, so I am already comfortable defining
models in `models.py` and using its familiar model and migration workflow.

When I asked AI what I could use, it suggested Peewee. I had not worked with
Peewee before, though, and I did not have enough time to stop and learn another
library for this project. Instead, I asked AI to help me create a small ORM
whose interface would be familiar to someone who already uses Django.

You might ask: why not import Django's ORM and use it by itself? Although parts
of Django can be imported separately, its ORM is designed around Django's
settings, application registry, and framework lifecycle. That makes it much
less independent than I wanted for a small standalone project.

That is how Mini ORM started: a compact SQLite ORM with a `models.py` file where
models are declared in a Django-inspired style, followed by lightweight
migration and query commands. It is not intended to replace Django or other
mature ORMs. It is a small, understandable tool for learning and for projects
that only need a focused set of ORM features.

Mini ORM is a small, dependency-free, Django-inspired object-relational mapper
for SQLite and Python 3.10+. It is designed for learning and compact projects
where you want model classes, queries, relationships, and lightweight schema
migrations without installing a large framework.

## Quick start

### 1. Download the project

Clone the repository or extract the ZIP, then open a terminal in its root:

```bash
cd mini-orm
```

No third-party package is required. You can optionally install the package in
editable mode:

```bash
python -m pip install -e .
```

### 2. Define a model

The included `models.py` contains a safe example:

```python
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
    id = IntegerField(primary_key=True, auto_increment=True)
    title = CharField(max_length=200)
    author = CharField(max_length=120)
    page_count = IntegerField(default=0)
    is_published = BooleanField(default=False)
    details = JSONField(null=True)
    created_at = DateTimeField(default=utcnow)

    class Meta:
        db_table = "books"
```

If you omit a primary key, Mini ORM automatically adds an auto-incrementing
integer `id` field.

### 3. Create or update the database schema

```bash
python manage_db.py
```

The default database is created at `data/miniorm.db`.

### 4. Create and query records

Run Python from the project root:

```python
from models import Book

book = Book.objects.create(
    title="The Little Database",
    author="Ada Example",
    page_count=180,
    is_published=True,
    details={"format": "paperback", "language": "English"},
)

print(book.pk)
print(Book.objects.count())

same_book = Book.objects.get(pk=book.pk)
published = Book.objects.filter(is_published=True)
long_books = Book.objects.filter(page_count__gte=150).order_by("-page_count")

for item in published:
    print(item.title)
```

### 5. Update and delete records

```python
book = Book.objects.get(pk=1)
book.page_count = 192
book.save()

book.delete()

# Delete several rows and return the number deleted:
deleted = Book.objects.filter(is_published=False).delete()
```

## Configure a different database path

Configure the path before running migrations or queries:

```python
from miniorm import Database

Database.get_default().configure("storage/my_app.db")
```

Every model uses the process-wide default `Database` instance.

## Fields

| Field | Python value | SQLite storage | Important options |
| --- | --- | --- | --- |
| `IntegerField` | `int` | `INTEGER` | `primary_key`, `auto_increment` |
| `BigIntegerField` | `int` | `INTEGER` | Same SQLite affinity as integers |
| `FloatField` | `float` | `REAL` | `null`, `default`, `unique` |
| `BooleanField` | `bool` | `INTEGER` | Stored as `0` or `1` |
| `CharField` | `str` | `TEXT` | Requires `max_length` |
| `TextField` | `str` | `TEXT` | For unrestricted text |
| `JSONField` | JSON-compatible values | `TEXT` | Automatically encodes and decodes JSON |
| `DateTimeField` | `datetime` | `TEXT` | `auto_now_add=True` is supported |
| `ForeignKey` | model instance or ID | `INTEGER` | `on_delete`, `related_name` |

All fields accept `null`, `default`, `unique`, and `primary_key` where those
options make sense.

## Relationships

Create the referenced model before the model containing the foreign key:

```python
from miniorm import CharField, ForeignKey, Model


class Author(Model):
    name = CharField(max_length=120)


class Article(Model):
    title = CharField(max_length=200)
    author = ForeignKey(Author, on_delete="CASCADE")
```

Then use either a saved model object or its ID:

```python
author = Author.objects.create(name="Grace Example")
article = Article.objects.create(title="SQLite Internals", author=author)

print(article.author.name)
print(article.author_id)
```

Supported `on_delete` actions are `CASCADE`, `RESTRICT`, `SET NULL`, and
`NO ACTION`.

## Query API

Managers support:

```python
Book.objects.create(...)
Book.objects.get(...)
Book.objects.filter(...)
Book.objects.all()
Book.objects.count()
Book.objects.exists()
Book.objects.first()
Book.objects.last()
Book.objects.delete()
```

QuerySets support chaining, iteration, indexing, `order_by()`, `count()`,
`exists()`, `first()`, `last()`, and `delete()`.

Available lookups:

```python
Book.objects.filter(title="Exact title")
Book.objects.filter(page_count__gt=100)
Book.objects.filter(page_count__gte=100)
Book.objects.filter(page_count__lt=500)
Book.objects.filter(page_count__lte=500)
Book.objects.filter(title__contains="Database")
Book.objects.filter(title__startswith="The")
Book.objects.filter(title__endswith="Guide")
Book.objects.filter(id__in=[1, 2, 3])
```

Use `-` for descending order:

```python
Book.objects.all().order_by("author", "-created_at")
```

`get()` raises `Book.DoesNotExist` when no row matches and
`Book.MultipleObjectsReturned` when more than one row matches.

## Transactions

Use the database context manager when several writes must succeed or fail
together:

```python
from miniorm import Database
from models import Book

database = Database.get_default()

with database.transaction():
    Book.objects.create(title="Volume I", author="A. Writer")
    Book.objects.create(title="Volume II", author="A. Writer")
```

Nested transaction blocks use SQLite savepoints.

## Migrations

`makemigrations()` compares imported model definitions with the last stored
schema snapshot. `migrate()` applies pending operations:

```python
import models  # Registers the model classes.
from miniorm import makemigrations, migrate

operations = makemigrations()
applied = migrate()
```

New tables are created directly. Changed tables are rebuilt inside a
transaction because SQLite cannot directly alter many column constraints.
Columns with matching names are copied into the replacement table.

When adding a required field to a table that already contains rows, give the
field a constant default or make it nullable. Back up important databases
before changing production schemas.

## How Mini ORM works

### Model registration

`ModelBase`, the model metaclass, finds `Field` objects in each class body,
preserves their declaration order, assigns column names, builds `_meta`, adds a
default manager, and registers concrete model classes for migrations.

### Field conversion

Each field converts values in both directions:

- `to_database()` validates and serializes Python values before SQL is run.
- `from_database()` converts stored SQLite values back into Python values.
- `column_definition()` builds the field's SQL definition.
- `deconstruct()` creates a stable schema description used by migrations.

### Saving models

A new model instance starts in an "adding" state. Its first `save()` generates
an `INSERT`; later calls generate an `UPDATE` using the primary key. Query
results are reconstructed with `Model._from_row()`.

### Building queries

`Manager` is the model-level entry point. It creates immutable-style
`QuerySet` clones as filters and ordering are added. Query parameters use
SQLite placeholders, and SQL identifiers are validated and quoted separately.

### Connections and concurrency

`Database` is a process-wide singleton with one SQLite connection per thread.
Writes are protected by a re-entrant lock. SQLite foreign keys, WAL mode, and a
busy timeout are enabled for every connection.

For async programs, run blocking ORM work in a worker thread, for example with
`await asyncio.to_thread(...)`. Mini ORM does not provide a native async query
API.

### Schema tracking

Two internal tables, `_miniorm_migrations` and `_miniorm_schema`, store pending
operations and the latest model schema snapshots. These are implementation
details and should not be edited manually.

## Project structure

```text
mini-orm/
├── miniorm/          # ORM implementation
├── data/             # Default SQLite database location
├── tests/            # Automated tests
├── manage_db.py      # Detect and apply schema changes
├── models.py         # Learning model; replace with your models
├── pyproject.toml
└── README.md
```

## Scope and limitations

Mini ORM intentionally stays small. It currently supports SQLite only and does
not implement joins, eager loading, many-to-many relations, aggregate
expressions, query slicing at SQL level, migration rollback files, or a native
async API. For large or migration-critical systems, consider a mature ORM such
as Django ORM or SQLAlchemy.

## Run the tests

```bash
python -m unittest discover -s tests -v
```

## License

Released under the MIT License. See `LICENSE`.
