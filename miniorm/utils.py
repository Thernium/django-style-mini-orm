"""Small utilities shared by the ORM."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def quote_identifier(identifier: str) -> str:
    """Safely quote an SQLite identifier."""
    if not _IDENTIFIER_RE.fullmatch(identifier):
        raise ValueError(f"Unsafe SQL identifier: {identifier!r}")
    return f'"{identifier}"'


def utcnow() -> datetime:
    """Return a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def import_string(path: str) -> Any:
    """Import an object from a dotted path."""
    module_path, _, attribute = path.rpartition(".")
    if not module_path:
        raise ImportError(f"Invalid import path: {path}")
    module = __import__(module_path, fromlist=[attribute])
    return getattr(module, attribute)
