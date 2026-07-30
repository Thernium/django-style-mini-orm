"""Schema-diff migrations for Mini ORM.

SQLite cannot directly alter or remove most column definitions.  Changed
tables are therefore rebuilt transactionally and data from unchanged column
names is copied into the replacement table.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Iterable

from .engine import Database
from .fields import ForeignKey
from .model import MODEL_REGISTRY, Model
from .utils import quote_identifier

MIGRATION_TABLE = "_miniorm_migrations"
SCHEMA_TABLE = "_miniorm_schema"


def _ensure_metadata_tables(database: Database) -> None:
    database.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {quote_identifier(MIGRATION_TABLE)} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            operations_json TEXT NOT NULL,
            applied_at TEXT NULL
        )
        """
    )
    database.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {quote_identifier(SCHEMA_TABLE)} (
            table_name TEXT PRIMARY KEY,
            schema_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )


def _schema_for_model(model: type[Model]) -> dict[str, Any]:
    return {
        "model": f"{model.__module__}.{model.__qualname__}",
        "table_name": model._meta.table_name,
        "fields": {
            name: field.deconstruct()
            for name, field in model._meta.fields.items()
        },
    }


def _load_schema(database: Database, table_name: str) -> dict[str, Any] | None:
    row = database.fetchone(
        f"SELECT schema_json FROM {quote_identifier(SCHEMA_TABLE)} "
        "WHERE table_name = ?",
        [table_name],
    )
    return json.loads(row["schema_json"]) if row else None


def makemigrations(
    models: Iterable[type[Model]] | None = None,
    *,
    database: Database | None = None,
) -> list[dict[str, Any]]:
    """Detect new tables plus added, removed, and changed model fields."""
    db = database or Database.get_default()
    _ensure_metadata_tables(db)
    selected_models = list(models or MODEL_REGISTRY)
    operations: list[dict[str, Any]] = []

    for model in selected_models:
        current = _schema_for_model(model)
        previous = _load_schema(db, model._meta.table_name)

        if previous is None and not _table_exists(db, current["table_name"]):
            operations.append(
                {
                    "operation": "create_table",
                    "model": current["model"],
                    "table_name": current["table_name"],
                }
            )
            continue

        # An existing database made by an older ORM may not have a schema
        # snapshot. Rebuild it once so its physical schema matches the model.
        if previous is None:
            previous_fields = _physical_schema(db, current["table_name"])
        else:
            previous_fields = previous.get("fields", {})

        current_fields = current["fields"]
        added = sorted(set(current_fields) - set(previous_fields))
        removed = sorted(set(previous_fields) - set(current_fields))
        changed = sorted(
            name
            for name in set(current_fields) & set(previous_fields)
            if current_fields[name] != previous_fields[name]
        )

        if added or removed or changed:
            operations.append(
                {
                    "operation": "alter_table",
                    "model": current["model"],
                    "table_name": current["table_name"],
                    "added_fields": added,
                    "removed_fields": removed,
                    "changed_fields": changed,
                }
            )

    if operations:
        db.execute(
            f"INSERT INTO {quote_identifier(MIGRATION_TABLE)} "
            "(created_at, operations_json, applied_at) VALUES (?, ?, NULL)",
            [
                datetime.now(timezone.utc).isoformat(),
                json.dumps(operations, sort_keys=True),
            ],
        )

    return operations


def migrate(
    models: Iterable[type[Model]] | None = None,
    *,
    database: Database | None = None,
) -> list[dict[str, Any]]:
    """Apply all pending lightweight migrations."""
    db = database or Database.get_default()
    _ensure_metadata_tables(db)
    selected_models = list(models or MODEL_REGISTRY)
    by_path = {
        f"{model.__module__}.{model.__qualname__}": model
        for model in selected_models
    }

    rows = db.fetchall(
        f"SELECT id, operations_json FROM {quote_identifier(MIGRATION_TABLE)} "
        "WHERE applied_at IS NULL ORDER BY id"
    )
    applied: list[dict[str, Any]] = []

    for row in rows:
        operations = json.loads(row["operations_json"])
        needs_rebuild = any(
            operation["operation"] == "alter_table"
            for operation in operations
        )
        if needs_rebuild:
            db.execute("PRAGMA foreign_keys = OFF")
        try:
            with db.transaction():
                for operation in operations:
                    model = by_path.get(operation["model"])
                    if model is None:
                        raise LookupError(
                            f"Model is not imported: {operation['model']}"
                        )

                    if operation["operation"] == "create_table":
                        _create_table(db, model)
                    elif operation["operation"] == "add_column":
                        # Backward compatibility with already-created pending
                        # migration records from the previous implementation.
                        _add_column(db, model, operation["field_name"])
                    elif operation["operation"] == "alter_table":
                        _rebuild_table(db, model)
                    else:
                        raise ValueError(
                            f"Unsupported migration operation: {operation}"
                        )
                    applied.append(operation)

                violations = db.fetchall("PRAGMA foreign_key_check")
                if violations:
                    first = dict(violations[0])
                    raise ValueError(
                        "Migration would leave invalid foreign keys: "
                        f"{first}"
                    )

                db.execute(
                    f"UPDATE {quote_identifier(MIGRATION_TABLE)} "
                    "SET applied_at = ? WHERE id = ?",
                    [datetime.now(timezone.utc).isoformat(), row["id"]],
                )
        finally:
            if needs_rebuild:
                db.execute("PRAGMA foreign_keys = ON")

    for model in selected_models:
        if _table_exists(db, model._meta.table_name):
            schema = _schema_for_model(model)
            db.execute(
                f"""
                INSERT INTO {quote_identifier(SCHEMA_TABLE)}
                    (table_name, schema_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(table_name) DO UPDATE SET
                    schema_json = excluded.schema_json,
                    updated_at = excluded.updated_at
                """,
                [
                    model._meta.table_name,
                    json.dumps(schema, sort_keys=True),
                    datetime.now(timezone.utc).isoformat(),
                ],
            )

    return applied


def _table_exists(database: Database, table_name: str) -> bool:
    row = database.fetchone(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        [table_name],
    )
    return row is not None


def _physical_schema(database: Database, table_name: str) -> dict[str, Any]:
    """Return a normalized snapshot for a table without stored metadata.

    Physical snapshots intentionally differ from model deconstruction, causing
    one adoption rebuild. Afterwards comparisons use the detailed model schema.
    """
    return {
        row["name"]: {
            "column": row["name"],
            "sql_type": row["type"],
            "null": not bool(row["notnull"]),
            "primary_key": bool(row["pk"]),
            "default_sql": row["dflt_value"],
        }
        for row in database.fetchall(
            f"PRAGMA table_info({quote_identifier(table_name)})"
        )
    }

def _create_table(database: Database, model: type[Model]) -> None:
    columns = ", ".join(
        field.column_definition()
        for field in model._meta.fields.values()
    )
    sql = (
        f"CREATE TABLE IF NOT EXISTS "
        f"{quote_identifier(model._meta.table_name)} ({columns})"
    )
    database.execute(sql)


def _rebuild_table(database: Database, model: type[Model]) -> None:
    """Recreate a table from its model and preserve compatible row data."""
    table_name = model._meta.table_name
    old_columns = {
        row["name"]
        for row in database.fetchall(
            f"PRAGMA table_info({quote_identifier(table_name)})"
        )
    }
    if not old_columns:
        _create_table(database, model)
        return

    # DROP TABLE also drops its explicit indexes and triggers. Preserve their
    # SQL and recreate them after the replacement table takes its final name.
    auxiliary_sql = [
        row["sql"]
        for row in database.fetchall(
            "SELECT sql FROM sqlite_master "
            "WHERE tbl_name = ? AND type IN ('index', 'trigger') "
            "AND sql IS NOT NULL ORDER BY type, name",
            [table_name],
        )
    ]

    temp_name = f"__miniorm_new_{table_name}"
    database.execute(f"DROP TABLE IF EXISTS {quote_identifier(temp_name)}")
    columns_sql = ", ".join(
        field.column_definition()
        for field in model._meta.fields.values()
    )
    database.execute(
        f"CREATE TABLE {quote_identifier(temp_name)} ({columns_sql})"
    )

    target_columns: list[str] = []
    select_parts: list[str] = []
    params: list[Any] = []
    for field in model._meta.fields.values():
        target_columns.append(quote_identifier(field.column_name))
        if field.column_name in old_columns:
            select_parts.append(quote_identifier(field.column_name))
        elif field.has_default:
            select_parts.append("?")
            params.append(field.to_database(field.get_default()))
        elif field.null:
            select_parts.append("NULL")
        elif (
            field.primary_key
            and getattr(field, "auto_increment", False)
        ):
            select_parts.append("NULL")
        else:
            raise ValueError(
                f"New field {model.__name__}.{field.name} must be nullable "
                "or have a default to preserve existing rows"
            )

    database.execute(
        f"INSERT INTO {quote_identifier(temp_name)} "
        f"({', '.join(target_columns)}) "
        f"SELECT {', '.join(select_parts)} "
        f"FROM {quote_identifier(table_name)}",
        params,
    )
    database.execute(f"DROP TABLE {quote_identifier(table_name)}")
    database.execute(
        f"ALTER TABLE {quote_identifier(temp_name)} "
        f"RENAME TO {quote_identifier(table_name)}"
    )
    for sql in auxiliary_sql:
        database.execute(sql)


def _column_exists(
    database: Database,
    table_name: str,
    column_name: str,
) -> bool:
    rows = database.fetchall(
        f"PRAGMA table_info({quote_identifier(table_name)})"
    )

    return any(row["name"] == column_name for row in rows)

def _add_column(
    database: Database,
    model: type[Model],
    field_name: str,
) -> None:
    field = model._meta.get_field(field_name)
    table_name = model._meta.table_name

    # The column may already exist after a previous partially completed
    # migration. Treat that operation as successfully applied.
    if _column_exists(
        database,
        table_name,
        field.column_name,
    ):
        return

    if field.primary_key:
        raise ValueError(
            "Adding a primary key to an existing table is unsupported"
        )

    if field.unique:
        raise ValueError(
            "Adding a unique field to an existing table is unsupported "
            "by this lightweight migration system"
        )

    if not field.null and not field.has_default:
        raise ValueError(
            f"New field {model.__name__}.{field_name} must be nullable "
            "or have a non-callable default"
        )

    if field.has_default and callable(field.default):
        raise ValueError(
            f"New field {model.__name__}.{field_name} uses a callable default. "
            "Make it nullable or use a constant default before migration."
        )

    definition = field.column_definition(
        include_references=False
    )

    sql = (
        f"ALTER TABLE {quote_identifier(table_name)} "
        f"ADD COLUMN {definition}"
    )

    database.execute(sql)
