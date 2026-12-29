"""Integration tests cho SQLite database dependency và sqliteai-vector."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from backend.app.core.config import clear_settings_cache, get_settings
from backend.app.core.error_code import ErrorCode
from backend.app.core.exception import AppException
from backend.app.dependencies.database import (
    CONFIG_VAR_EMBEDDING_DIMENSIONS,
    CONFIG_VAR_VECTOR_DISTANCE,
    CONFIG_VAR_VECTOR_TYPE,
    get_db_engine,
    get_db_session,
    get_vector_extension_path,
    get_vector_extension_version,
    init_db,
    init_vector_column,
)
from backend.app.models import Config, Img


def test_init_db_creates_file_pragmas_and_loads_vector_extension(
    tmp_path: Path,
) -> None:
    db_path = init_db()
    expected_path = (tmp_path / "data" / "toolmeme.db").resolve()

    assert db_path == expected_path
    assert db_path.exists()
    assert (
        Path(f"{get_vector_extension_path()}.dll").exists()
        or Path(get_vector_extension_path()).parent.exists()
    )

    version = get_vector_extension_version()
    assert version
    assert version[0].isdigit()

    with get_db_engine().connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar_one()
        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar_one()
        tables = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                )
            ).fetchall()
        }

    assert str(journal_mode).lower() == "wal"
    assert foreign_keys == 1
    assert tables - {"_sqliteai_vector"} == {"config", "img"}


def test_get_db_session_commit_rollback_and_unique_constraints() -> None:
    init_db()

    with get_db_session() as session:
        session.add(Config(var="theme", value="dark"))
        session.add(Img(path="a/cat.png", emb=None))

    with pytest.raises(RuntimeError, match="force rollback"):
        with get_db_session() as session:
            session.add(Config(var="should_rollback", value="1"))
            raise RuntimeError("force rollback")

    with get_db_session() as session:
        assert session.scalar(select(Config).where(Config.var == "theme")) is not None
        assert (
            session.scalar(select(Config).where(Config.var == "should_rollback"))
            is None
        )
        img_row = session.scalar(select(Img).where(Img.path == "a/cat.png"))
        assert img_row is not None
        assert img_row.emb is None

    with pytest.raises(IntegrityError):
        with get_db_session() as session:
            session.add(Config(var="theme", value="light"))

    with pytest.raises(IntegrityError):
        with get_db_session() as session:
            session.add(Img(path="a/cat.png", emb=None))


def test_vector_insert_full_scan_and_auto_init_on_reconnect() -> None:
    init_db()

    with get_db_session() as session:
        options = init_vector_column(
            session,
            3,
            vector_type="FLOAT32",
            distance="COSINE",
            persist_config=True,
        )
        assert options == "type=FLOAT32,dimension=3,distance=COSINE"

        session.execute(
            text(
                "INSERT INTO img (path, emb) VALUES "
                "('cat.png', vector_as_f32('[1.0, 0.0, 0.0]')), "
                "('dog.png', vector_as_f32('[0.0, 1.0, 0.0]')), "
                "('fox.png', vector_as_f32('[0.9, 0.1, 0.0]')), "
                "('pending.png', NULL)"
            )
        )

        rows = session.execute(
            text(
                "SELECT i.path, v.distance "
                "FROM vector_full_scan('img', 'emb', vector_as_f32('[1.0, 0.0, 0.0]'), 2) AS v "
                "JOIN img AS i ON i.id = v.rowid "
                "ORDER BY v.distance ASC"
            )
        ).fetchall()

        assert [row[0] for row in rows] == ["cat.png", "fox.png"]
        assert rows[0][1] == pytest.approx(0.0, abs=1e-6)
        assert rows[1][1] < 0.02

        cfg_dim = session.scalar(
            select(Config).where(Config.var == CONFIG_VAR_EMBEDDING_DIMENSIONS)
        )
        cfg_type = session.scalar(
            select(Config).where(Config.var == CONFIG_VAR_VECTOR_TYPE)
        )
        cfg_dist = session.scalar(
            select(Config).where(Config.var == CONFIG_VAR_VECTOR_DISTANCE)
        )
        assert cfg_dim is not None and cfg_dim.value == "3"
        assert cfg_type is not None and cfg_type.value == "FLOAT32"
        assert cfg_dist is not None and cfg_dist.value == "COSINE"

    # Đóng engine, xóa cache và mở kết nối hoàn toàn mới để kiểm tra auto vector_init từ bảng config
    clear_settings_cache()

    with get_db_session() as fresh_session:
        reloaded_rows = fresh_session.execute(
            text(
                "SELECT i.path, v.distance "
                "FROM vector_full_scan('img', 'emb', vector_as_f32('[1.0, 0.0, 0.0]'), 2) AS v "
                "JOIN img AS i ON i.id = v.rowid "
                "ORDER BY v.distance ASC"
            )
        ).fetchall()
        assert [row[0] for row in reloaded_rows] == ["cat.png", "fox.png"]


def test_init_db_uses_settings_embedding_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IMGSEARCH_EMBEDDING_DIMENSIONS", "4")
    clear_settings_cache()
    assert get_settings().embedding_dimensions == 4

    init_db()

    with get_db_session() as session:
        session.execute(
            text(
                "INSERT INTO img (path, emb) VALUES "
                "('vec4.png', vector_as_f32('[1.0, 0.0, 0.0, 0.0]'))"
            )
        )
        rows = session.execute(
            text(
                "SELECT i.path, v.distance "
                "FROM vector_full_scan('img', 'emb', vector_as_f32('[1.0, 0.0, 0.0, 0.0]'), 1) AS v "
                "JOIN img AS i ON i.id = v.rowid"
            )
        ).fetchall()
        assert rows[0][0] == "vec4.png"
        assert rows[0][1] == pytest.approx(0.0, abs=1e-6)


def test_init_vector_column_validation_errors() -> None:
    init_db()

    with get_db_session() as session:
        for invalid_dim in (0, -5, True):
            with pytest.raises(AppException) as exc_info:
                init_vector_column(session, invalid_dim)  # type: ignore[arg-type]
            assert exc_info.value.error_code == ErrorCode.VALIDATION_ERROR

        with pytest.raises(AppException) as type_exc:
            init_vector_column(session, 3, vector_type="FLOAT64")
        assert type_exc.value.error_code == ErrorCode.VALIDATION_ERROR

        with pytest.raises(AppException) as dist_exc:
            init_vector_column(session, 3, distance="MANHATTAN")
        assert dist_exc.value.error_code == ErrorCode.VALIDATION_ERROR

        with pytest.raises(AppException) as tbl_exc:
            init_vector_column(session, 3, table="img; DROP TABLE img;")
        assert tbl_exc.value.error_code == ErrorCode.VALIDATION_ERROR


def test_backend_database_does_not_import_qt() -> None:
    import sys

    assert "PySide6" not in sys.modules
    assert "PyQt6" not in sys.modules
