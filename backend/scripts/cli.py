"""Entrypoint Typer CLI cho các tác vụ quản trị backend ToolMeme."""

from __future__ import annotations

import typer

from backend.scripts.db import db_app

app = typer.Typer(
    name="cli",
    help="Công cụ CLI quản trị cơ sở dữ liệu và hệ thống ToolMeme.",
    no_args_is_help=True,
)
app.add_typer(db_app, name="db")


if __name__ == "__main__":
    app()
