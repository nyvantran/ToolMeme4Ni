"""Các lệnh CLI quản trị cơ sở dữ liệu SQLite và sqliteai-vector."""

from __future__ import annotations

import typer
from sqlalchemy import text

from backend.app.core.config import get_settings
from backend.app.dependencies.database import (
    DEFAULT_VECTOR_DISTANCE,
    DEFAULT_VECTOR_TYPE,
    get_db_engine,
    get_vector_extension_version,
    init_db,
)
from backend.app.models import Base

db_app = typer.Typer(
    name="db",
    help="Quản trị cơ sở dữ liệu SQLite và extension sqliteai-vector.",
    no_args_is_help=True,
)


@db_app.command("create")
def create_db(
    dimension: int | None = typer.Option(
        None,
        "--dimension",
        "-d",
        min=1,
        help="Số chiều vector cho vector_init trên bảng img.emb.",
    ),
    vector_type: str = typer.Option(
        DEFAULT_VECTOR_TYPE,
        "--vector-type",
        help="Kiểu phần tử vector (ví dụ: FLOAT32, FLOAT16, INT8).",
    ),
    distance: str = typer.Option(
        DEFAULT_VECTOR_DISTANCE,
        "--distance",
        help="Độ đo khoảng cách (COSINE, L2, SQUARED_L2, L1, DOT, HAMMING).",
    ),
    persist_config: bool = typer.Option(
        True,
        "--persist-config/--no-persist-config",
        help="Lưu thông số vector_init vào bảng config nếu có dimension.",
    ),
) -> None:
    """Khởi tạo file SQLite DB, các bảng ORM (config, img) và kiểm tra sqlite-vector."""
    db_path = init_db(
        dimension=dimension,
        vector_type=vector_type,
        distance=distance,
        persist_vector_config=persist_config,
    )
    engine = get_db_engine()
    with engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar_one()
    vector_version = get_vector_extension_version()
    tables = ", ".join(sorted(Base.metadata.tables.keys()))

    typer.echo(f"Database created: {db_path}")
    typer.echo(f"Journal mode: {journal_mode}")
    typer.echo(f"sqlite-vector version: {vector_version}")
    typer.echo(f"Tables: {tables}")


@db_app.command("inspect")
def inspect_db() -> None:
    """Kiểm tra trạng thái file SQLite, sqlite-vector, các bảng và số dòng hiện có."""
    settings = get_settings()
    db_path = settings.sqlite_db_path
    if db_path is None or not db_path.exists():
        typer.echo(f"Database file not found: {db_path}", err=True)
        raise typer.Exit(code=1)

    engine = get_db_engine()
    with engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar_one()
        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar_one()
        vector_version = conn.execute(text("SELECT vector_version()")).scalar_one()

        table_rows = conn.execute(
            text(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            )
        ).fetchall()

        typer.echo(f"Database path: {db_path}")
        typer.echo(f"File size: {db_path.stat().st_size} bytes")
        typer.echo(f"Journal mode: {journal_mode}")
        typer.echo(f"Foreign keys: {foreign_keys}")
        typer.echo(f"sqlite-vector version: {vector_version}")
        typer.echo(f"Tables ({len(table_rows)}):")

        for (table_name,) in table_rows:
            quoted_name = '"' + str(table_name).replace('"', '""') + '"'
            col_rows = conn.execute(
                text(f"PRAGMA table_info({quoted_name})")
            ).fetchall()
            columns = ", ".join(f"{row[1]}:{row[2] or 'ANY'}" for row in col_rows)
            row_count = conn.execute(
                text(f"SELECT COUNT(*) FROM {quoted_name}")
            ).scalar_one()
            typer.echo(f"  - {table_name} ({row_count} rows): {columns}")


@db_app.command("drop")
def drop_db(
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Xác nhận xóa toàn bộ bảng trong cơ sở dữ liệu.",
    ),
) -> None:
    """Xóa toàn bộ bảng ORM khỏi cơ sở dữ liệu SQLite hiện tại."""
    if not yes:
        typer.echo(
            "Thao tác nguy hiểm: truyền cờ --yes để xác nhận xóa toàn bộ bảng.",
            err=True,
        )
        raise typer.Exit(code=1)

    engine = get_db_engine()
    Base.metadata.drop_all(bind=engine)
    typer.echo(f"Dropped all tables in: {get_settings().sqlite_db_path}")
