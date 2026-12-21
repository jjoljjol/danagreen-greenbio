"""DryAlex store package — SQLite + FTS5 persistence."""

from .db import (
    DEFAULT_DB_PATH,
    clean_doi,
    ensure_stub_work,
    get_connection,
    init_db,
    record_to_openalex,
    synthetic_edge_stub,
    upsert_work,
)

__all__ = [
    "DEFAULT_DB_PATH",
    "clean_doi",
    "ensure_stub_work",
    "get_connection",
    "init_db",
    "record_to_openalex",
    "synthetic_edge_stub",
    "upsert_work",
]
