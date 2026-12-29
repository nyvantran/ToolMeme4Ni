"""Public exports cho tầng Dependencies (backend.app.dependencies)."""

from __future__ import annotations

from backend.app.dependencies.database import (
    CONFIG_VAR_EMBEDDING_DIMENSIONS,
    CONFIG_VAR_VECTOR_DISTANCE,
    CONFIG_VAR_VECTOR_TYPE,
    DEFAULT_VECTOR_COLUMN,
    DEFAULT_VECTOR_DISTANCE,
    DEFAULT_VECTOR_TABLE,
    DEFAULT_VECTOR_TYPE,
    SUPPORTED_VECTOR_DISTANCES,
    SUPPORTED_VECTOR_TYPES,
    clear_database_cache,
    get_db_engine,
    get_db_session,
    get_session_factory,
    get_vector_extension_path,
    get_vector_extension_version,
    init_db,
    init_vector_column,
    load_sqlite_vector_extension,
)

__all__ = [
    "CONFIG_VAR_EMBEDDING_DIMENSIONS",
    "CONFIG_VAR_VECTOR_DISTANCE",
    "CONFIG_VAR_VECTOR_TYPE",
    "DEFAULT_VECTOR_COLUMN",
    "DEFAULT_VECTOR_DISTANCE",
    "DEFAULT_VECTOR_TABLE",
    "DEFAULT_VECTOR_TYPE",
    "SUPPORTED_VECTOR_DISTANCES",
    "SUPPORTED_VECTOR_TYPES",
    "clear_database_cache",
    "get_db_engine",
    "get_db_session",
    "get_session_factory",
    "get_vector_extension_path",
    "get_vector_extension_version",
    "init_db",
    "init_vector_column",
    "load_sqlite_vector_extension",
]
