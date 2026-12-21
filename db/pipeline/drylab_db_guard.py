"""shared-services/libs/drylab_db_guard.py — Fail-closed SQLite schema version guard.

All core DB connection sites route through ``connect_guarded()`` so that schema
drift (``PRAGMA user_version != EXPECTED_DB_VERSIONS[db_name]``) fails loudly at
connection time rather than silently reading or writing unmigrated tables.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DB_DIR = REPO_ROOT / "40-data" / "schemas" / "db"

EXPECTED_DB_VERSIONS: Dict[str, int] = {
    "reference": 1,
    "neural": 1,
    "vectors": 2,
    "dryalex": 1,
}

SCHEMA_DDL_FILES: Dict[str, str] = {
    "reference": "reference-v1.sql",
    "neural": "neural-v1.sql",
    "vectors": "vectors-v2.sql",
    "dryalex": "dryalex-v1.sql",
}


class SchemaDriftError(RuntimeError):
    """Raised when an SQLite database fails fail-closed schema/version checks."""


def load_schema_sql(db_name: str) -> str:
    """Load the canonical DDL SQL file for ``db_name`` from ``40-data/schemas/db/``."""
    filename = SCHEMA_DDL_FILES.get(db_name)
    if filename is None:
        raise ValueError(f"Unknown database key: {db_name!r}")
    ddl_path = SCHEMA_DB_DIR / filename
    if not ddl_path.is_file():
        raise FileNotFoundError(f"Canonical DDL file missing: {ddl_path}")
    return ddl_path.read_text(encoding="utf-8")


def verify_db_version(conn: sqlite3.Connection, db_name: str) -> int:
    """Verify ``PRAGMA user_version`` matches ``EXPECTED_DB_VERSIONS[db_name]``.

    Returns the verified integer version or raises ``SchemaDriftError``.
    """
    expected = EXPECTED_DB_VERSIONS.get(db_name)
    if expected is None:
        raise ValueError(f"Unknown database key: {db_name!r}")
    row = conn.execute("PRAGMA user_version;").fetchone()
    got = int(row[0]) if row is not None else 0
    if got != expected:
        raise SchemaDriftError(
            f"schema drift: {db_name} v{got} != v{expected} — 마이그레이션 필요"
        )
    return got


def _has_user_tables(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
    ).fetchone()
    return bool(row and int(row[0]) > 0)


def connect_guarded(
    db_path: Path | str,
    db_name: str,
    *,
    row_factory: Any = None,
    wal: bool = True,
    synchronous_normal: bool = False,
    foreign_keys: bool = True,
    init_if_empty: bool = False,
) -> sqlite3.Connection:
    """Open an SQLite connection, optionally initialize empty DBs, and enforce version.

    For pre-existing non-empty databases whose ``PRAGMA user_version`` differs
    from ``EXPECTED_DB_VERSIONS[db_name]``, closes the connection and raises
    ``SchemaDriftError`` (fail-closed).
    """
    if db_name not in EXPECTED_DB_VERSIONS:
        raise ValueError(f"Unknown database key: {db_name!r}")

    raw_path = str(db_path)
    is_uri = raw_path.startswith("file:")
    if raw_path != ":memory:" and not is_uri:
        Path(raw_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(raw_path, uri=is_uri)
    try:
        if row_factory is not None:
            conn.row_factory = row_factory
        if wal and raw_path != ":memory:":
            conn.execute("PRAGMA journal_mode=WAL;")
        if synchronous_normal:
            conn.execute("PRAGMA synchronous=NORMAL;")
        if foreign_keys:
            conn.execute("PRAGMA foreign_keys=ON;")

        cur_row = conn.execute("PRAGMA user_version;").fetchone()
        cur_ver = int(cur_row[0]) if cur_row is not None else 0
        if init_if_empty and cur_ver == 0 and not _has_user_tables(conn):
            conn.executescript(load_schema_sql(db_name))

        verify_db_version(conn, db_name)
    except Exception:
        conn.close()
        raise
    return conn
