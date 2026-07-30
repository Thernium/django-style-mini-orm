"""SQLite connection and transaction management."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator, Iterable, Sequence

from .exceptions import DatabaseError


class Database:
    """Singleton SQLite database manager.

    The singleton owns one connection per thread. This keeps concurrent
    application code predictable while allowing the process to share one
    database configuration.
    """

    _instance: "Database | None" = None
    _instance_lock = threading.Lock()

    def __new__(cls, path: str | Path | None = None) -> "Database":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
        return cls._instance

    def __init__(self, path: str | Path | None = None) -> None:
        if self._initialized:
            if path is not None:
                self.configure(path)
            return

        default_path = Path.cwd() / "data" / "miniorm.db"
        self._path = Path(path) if path is not None else default_path
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._initialized = True

    @classmethod
    def get_default(cls) -> "Database":
        """Return the process-wide database manager."""
        return cls()

    @property
    def path(self) -> Path:
        return self._path

    def configure(self, path: str | Path) -> None:
        """Change the database file path and close this thread's old connection."""
        new_path = Path(path)
        if new_path == self._path:
            return
        self.close()
        self._path = new_path

    def _create_connection(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            self._path,
            timeout=30.0,
            isolation_level=None,
            check_same_thread=True,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    @property
    def connection(self) -> sqlite3.Connection:
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = self._create_connection()
            self._local.connection = connection
            self._local.transaction_depth = 0
        return connection

    def close(self) -> None:
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            connection.close()
            self._local.connection = None
            self._local.transaction_depth = 0

    def execute(
        self,
        sql: str,
        params: Sequence[Any] | None = None,
    ) -> sqlite3.Cursor:
        """Execute SQL and automatically commit outside explicit transactions."""
        try:
            with self._write_lock:
                cursor = self.connection.execute(sql, tuple(params or ()))
                return cursor
        except sqlite3.Error as exc:
            raise DatabaseError(str(exc)) from exc

    def executemany(
        self,
        sql: str,
        params: Iterable[Sequence[Any]],
    ) -> sqlite3.Cursor:
        try:
            with self._write_lock:
                return self.connection.executemany(sql, params)
        except sqlite3.Error as exc:
            raise DatabaseError(str(exc)) from exc

    def fetchone(
        self,
        sql: str,
        params: Sequence[Any] | None = None,
    ) -> sqlite3.Row | None:
        return self.execute(sql, params).fetchone()

    def fetchall(
        self,
        sql: str,
        params: Sequence[Any] | None = None,
    ) -> list[sqlite3.Row]:
        return list(self.execute(sql, params).fetchall())

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Run statements atomically.

        Nested transactions use SQLite savepoints.
        """
        connection = self.connection
        depth = getattr(self._local, "transaction_depth", 0)
        savepoint = f"miniorm_sp_{depth}"

        try:
            with self._write_lock:
                if depth == 0:
                    connection.execute("BEGIN")
                else:
                    connection.execute(f"SAVEPOINT {savepoint}")
                self._local.transaction_depth = depth + 1

            yield connection

            with self._write_lock:
                if depth == 0:
                    connection.execute("COMMIT")
                else:
                    connection.execute(f"RELEASE SAVEPOINT {savepoint}")
        except Exception:
            with self._write_lock:
                if depth == 0:
                    connection.execute("ROLLBACK")
                else:
                    connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        finally:
            self._local.transaction_depth = depth
