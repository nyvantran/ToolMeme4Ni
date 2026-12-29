"""Quản lý SQLite engine, sqliteai-vector extension và Unit-of-Work session."""

from __future__ import annotations

import importlib.resources
import logging
import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import Settings, get_settings, register_cache_clearer
from backend.app.core.error_code import ErrorCode
from backend.app.core.exception import AppException

logger = logging.getLogger(__name__)

SUPPORTED_VECTOR_TYPES = frozenset(
    {"FLOAT32", "FLOAT16", "BFLOAT16", "INT8", "UINT8", "BIT"}
)
SUPPORTED_VECTOR_DISTANCES = frozenset(
    {"COSINE", "L2", "SQUARED_L2", "L1", "DOT", "HAMMING"}
)

DEFAULT_VECTOR_TYPE = "FLOAT32"
DEFAULT_VECTOR_DISTANCE = "COSINE"
DEFAULT_VECTOR_TABLE = "img"
DEFAULT_VECTOR_COLUMN = "emb"

CONFIG_VAR_EMBEDDING_DIMENSIONS = "embedding_dimensions"
CONFIG_VAR_VECTOR_TYPE = "vector_type"
CONFIG_VAR_VECTOR_DISTANCE = "vector_distance"

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _platform_binary_filename() -> str:
    """Trả về tên file thư viện động của sqlite-vector theo hệ điều hành."""
    if os.name == "nt":
        return "vector.dll"
    if sys.platform == "darwin":
        return "vector.dylib"
    return "vector.so"


def get_vector_extension_path() -> str:
    """Tìm đường dẫn nạp extension sqliteai-vector từ gói đã cài đặt."""
    try:
        binaries_dir = importlib.resources.files("sqlite_vector.binaries")
    except ModuleNotFoundError as exc:
        raise AppException(
            ErrorCode.VECTOR_STORE_ERROR,
            "Chưa cài đặt gói 'sqliteai-vector' trong môi trường Python.",
            cause=exc,
        ) from exc

    binary_file = binaries_dir / _platform_binary_filename()
    if not binary_file.is_file():
        raise AppException(
            ErrorCode.VECTOR_STORE_ERROR,
            f"Không tìm thấy binary sqlite-vector tại '{binary_file}'.",
        )
    return str(binaries_dir / "vector")


def load_sqlite_vector_extension(dbapi_connection: Any) -> None:
    """Nạp extension sqliteai-vector lên kết nối sqlite3 thô một cách an toàn."""
    if not hasattr(dbapi_connection, "enable_load_extension") or not hasattr(
        dbapi_connection, "load_extension"
    ):
        raise AppException(
            ErrorCode.VECTOR_STORE_ERROR,
            "Trình điều khiển SQLite hiện tại không hỗ trợ enable_load_extension.",
        )

    ext_path = get_vector_extension_path()
    try:
        dbapi_connection.enable_load_extension(True)
        dbapi_connection.load_extension(ext_path)
    except AppException:
        raise
    except Exception as exc:
        raise AppException(
            ErrorCode.VECTOR_STORE_ERROR,
            f"Không thể nạp extension sqliteai-vector: {exc}",
            cause=exc,
        ) from exc
    finally:
        try:
            dbapi_connection.enable_load_extension(False)
        except Exception:
            logger.warning(
                "Không thể tắt lại enable_load_extension sau khi nạp extension.",
                exc_info=True,
            )


def _validate_sql_identifier(name: str, field_name: str) -> str:
    """Kiểm tra tên bảng/cột SQLite hợp lệ để tránh SQL injection."""
    cleaned = name.strip()
    if not _IDENTIFIER_PATTERN.match(cleaned):
        raise AppException(
            ErrorCode.VALIDATION_ERROR,
            f"Tên {field_name} không hợp lệ: {name!r}.",
        )
    return cleaned


def _build_vector_init_options(
    dimension: int,
    vector_type: str = DEFAULT_VECTOR_TYPE,
    distance: str = DEFAULT_VECTOR_DISTANCE,
) -> str:
    """Kiểm tra và định dạng chuỗi tùy chọn truyền cho hàm vector_init()."""
    if not isinstance(dimension, int) or isinstance(dimension, bool) or dimension < 1:
        raise AppException(
            ErrorCode.VALIDATION_ERROR,
            "Số chiều vector (dimension) phải là số nguyên dương >= 1.",
        )

    normalized_type = vector_type.strip().upper()
    if normalized_type not in SUPPORTED_VECTOR_TYPES:
        raise AppException(
            ErrorCode.VALIDATION_ERROR,
            f"Kiểu vector không được hỗ trợ: {vector_type!r}.",
        )

    normalized_distance = distance.strip().upper()
    if normalized_distance not in SUPPORTED_VECTOR_DISTANCES:
        raise AppException(
            ErrorCode.VALIDATION_ERROR,
            f"Độ đo khoảng cách vector không được hỗ trợ: {distance!r}.",
        )

    return (
        f"type={normalized_type},dimension={dimension},distance={normalized_distance}"
    )


def _table_exists(cursor: Any, table_name: str) -> bool:
    """Kiểm tra bảng có tồn tại trong SQLite hiện tại hay chưa."""
    row = cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _read_config_map(cursor: Any) -> dict[str, str]:
    """Đọc các cấu hình vector từ bảng `config` nếu bảng đã tồn tại."""
    if not _table_exists(cursor, "config"):
        return {}
    rows = cursor.execute(
        "SELECT var, value FROM config WHERE var IN (?, ?, ?)",
        (
            CONFIG_VAR_EMBEDDING_DIMENSIONS,
            CONFIG_VAR_VECTOR_TYPE,
            CONFIG_VAR_VECTOR_DISTANCE,
        ),
    ).fetchall()
    return {
        str(var): str(val) for var, val in rows if var is not None and val is not None
    }


def _resolve_auto_vector_init_params(
    cursor: Any,
    settings: Settings,
) -> tuple[int, str, str] | None:
    """Xác định tham số tự động gọi vector_init('img', 'emb', ...) khi mở kết nối."""
    if not _table_exists(cursor, DEFAULT_VECTOR_TABLE):
        return None

    config_map = _read_config_map(cursor)
    dimension: int | None = settings.embedding_dimensions
    if dimension is None:
        raw_dim = config_map.get(CONFIG_VAR_EMBEDDING_DIMENSIONS, "").strip()
        if raw_dim:
            try:
                parsed = int(raw_dim)
                if parsed >= 1:
                    dimension = parsed
                else:
                    logger.warning(
                        "Giá trị %s trong bảng config không hợp lệ (< 1): %r",
                        CONFIG_VAR_EMBEDDING_DIMENSIONS,
                        raw_dim,
                    )
            except ValueError:
                logger.warning(
                    "Không thể phân tích %s trong bảng config: %r",
                    CONFIG_VAR_EMBEDDING_DIMENSIONS,
                    raw_dim,
                )

    if dimension is None:
        return None

    raw_type = config_map.get(CONFIG_VAR_VECTOR_TYPE, DEFAULT_VECTOR_TYPE)
    vector_type = raw_type.strip().upper()
    if vector_type not in SUPPORTED_VECTOR_TYPES:
        logger.warning(
            "Giá trị %s không hợp lệ (%r), dùng mặc định %s.",
            CONFIG_VAR_VECTOR_TYPE,
            raw_type,
            DEFAULT_VECTOR_TYPE,
        )
        vector_type = DEFAULT_VECTOR_TYPE

    raw_distance = config_map.get(CONFIG_VAR_VECTOR_DISTANCE, DEFAULT_VECTOR_DISTANCE)
    distance = raw_distance.strip().upper()
    if distance not in SUPPORTED_VECTOR_DISTANCES:
        logger.warning(
            "Giá trị %s không hợp lệ (%r), dùng mặc định %s.",
            CONFIG_VAR_VECTOR_DISTANCE,
            raw_distance,
            DEFAULT_VECTOR_DISTANCE,
        )
        distance = DEFAULT_VECTOR_DISTANCE

    return dimension, vector_type, distance


def _on_sqlite_connect(
    dbapi_connection: Any,
    _connection_record: Any,
    *,
    settings: Settings,
) -> None:
    """Thiết lập PRAGMA SQLite, nạp sqlite-vector và tự khởi tạo cột vector nếu đủ điều kiện."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")

        load_sqlite_vector_extension(dbapi_connection)

        auto_params = _resolve_auto_vector_init_params(cursor, settings)
        if auto_params is not None:
            dimension, vector_type, distance = auto_params
            options = _build_vector_init_options(
                dimension=dimension,
                vector_type=vector_type,
                distance=distance,
            )
            cursor.execute(
                "SELECT vector_init(?, ?, ?)",
                (DEFAULT_VECTOR_TABLE, DEFAULT_VECTOR_COLUMN, options),
            )
    finally:
        cursor.close()


@lru_cache(maxsize=1)
def get_db_engine() -> Engine:
    """Trả về SQLAlchemy Engine dùng chung cho SQLite (có cache singleton)."""
    settings = get_settings()
    if settings.sqlite_db_path is None:
        raise AppException(
            ErrorCode.CONFIG_INVALID,
            "Đường dẫn SQLite database (sqlite_db_path) chưa được cấu hình.",
        )

    db_path = settings.sqlite_db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        future=True,
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _handle_connect(dbapi_connection: Any, connection_record: Any) -> None:
        _on_sqlite_connect(
            dbapi_connection,
            connection_record,
            settings=settings,
        )

    return engine


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Trả về sessionmaker gắn với SQLite engine hiện tại."""
    return sessionmaker(
        bind=get_db_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@contextmanager
def get_db_session() -> Iterator[Session]:
    """Context manager Unit-of-Work: tự commit khi thành công và rollback khi có lỗi."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _upsert_config_values(session: Session, pairs: dict[str, str]) -> None:
    """Ghi hoặc cập nhật các biến cấu hình vào bảng `config`."""
    from backend.app.models.config import Config

    for var_name, value in pairs.items():
        existing = session.scalar(select(Config).where(Config.var == var_name))
        if existing is None:
            session.add(Config(var=var_name, value=value))
        else:
            existing.value = value
    session.flush()


def init_vector_column(
    session: Session,
    dimension: int,
    *,
    vector_type: str = DEFAULT_VECTOR_TYPE,
    distance: str = DEFAULT_VECTOR_DISTANCE,
    table: str = DEFAULT_VECTOR_TABLE,
    column: str = DEFAULT_VECTOR_COLUMN,
    persist_config: bool = False,
) -> str:
    """Khởi tạo cấu hình vector_init trên cột BLOB và tùy chọn lưu cấu hình vào bảng `config`."""
    safe_table = _validate_sql_identifier(table, "table")
    safe_column = _validate_sql_identifier(column, "column")
    options = _build_vector_init_options(
        dimension=dimension,
        vector_type=vector_type,
        distance=distance,
    )

    try:
        session.execute(
            text("SELECT vector_init(:table, :column, :options)"),
            {
                "table": safe_table,
                "column": safe_column,
                "options": options,
            },
        )
    except Exception as exc:
        raise AppException(
            ErrorCode.VECTOR_STORE_ERROR,
            f"Không thể gọi vector_init cho {safe_table}.{safe_column}: {exc}",
            cause=exc,
        ) from exc

    if persist_config:
        _upsert_config_values(
            session,
            {
                CONFIG_VAR_EMBEDDING_DIMENSIONS: str(dimension),
                CONFIG_VAR_VECTOR_TYPE: vector_type.strip().upper(),
                CONFIG_VAR_VECTOR_DISTANCE: distance.strip().upper(),
            },
        )
    return options


def get_vector_extension_version(session: Session | None = None) -> str:
    """Truy vấn phiên bản extension sqliteai-vector đang được nạp."""
    if session is not None:
        version = session.execute(text("SELECT vector_version()")).scalar_one()
        return str(version)

    with get_db_engine().connect() as conn:
        version = conn.execute(text("SELECT vector_version()")).scalar_one()
        return str(version)


def init_db(
    *,
    engine: Engine | None = None,
    dimension: int | None = None,
    vector_type: str = DEFAULT_VECTOR_TYPE,
    distance: str = DEFAULT_VECTOR_DISTANCE,
    persist_vector_config: bool = False,
) -> Path:
    """Tạo file CSDL SQLite, khởi tạo schema ORM và xác minh extension sqliteai-vector."""
    from backend.app.models import Base

    target_engine = engine or get_db_engine()
    Base.metadata.create_all(bind=target_engine)

    effective_dimension = (
        dimension if dimension is not None else get_settings().embedding_dimensions
    )

    with Session(bind=target_engine) as session:
        get_vector_extension_version(session)
        if effective_dimension is not None:
            init_vector_column(
                session,
                effective_dimension,
                vector_type=vector_type,
                distance=distance,
                persist_config=persist_vector_config,
            )
            session.commit()

    db_file = target_engine.url.database
    if db_file and db_file != ":memory:":
        return Path(db_file).resolve()
    settings_path = get_settings().sqlite_db_path
    assert settings_path is not None
    return settings_path


def clear_database_cache() -> None:
    """Giải phóng connection pool và xóa cache engine/session khi reload cấu hình."""
    try:
        if get_db_engine.cache_info().currsize > 0:
            get_db_engine().dispose()
    except Exception:
        logger.warning(
            "Không thể dispose SQLAlchemy engine khi xóa cache.",
            exc_info=True,
        )
    finally:
        get_session_factory.cache_clear()
        get_db_engine.cache_clear()


register_cache_clearer(clear_database_cache)
