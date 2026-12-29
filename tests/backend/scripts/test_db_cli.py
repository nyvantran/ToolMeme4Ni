"""CLI tests cho lệnh quản trị DB (`backend.scripts.cli db`)."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from backend.scripts.cli import app

runner = CliRunner()


def test_db_cli_create_inspect_and_drop(tmp_path: Path) -> None:
    expected_db = (tmp_path / "data" / "toolmeme.db").resolve()

    inspect_missing = runner.invoke(app, ["db", "inspect"])
    assert inspect_missing.exit_code == 1
    assert "Database file not found" in inspect_missing.output

    create_result = runner.invoke(
        app,
        ["db", "create", "--dimension", "4", "--persist-config"],
    )
    assert create_result.exit_code == 0, create_result.output
    assert str(expected_db) in create_result.output
    assert "Journal mode: wal" in create_result.output
    assert "Tables: config, img" in create_result.output
    assert expected_db.exists()

    inspect_result = runner.invoke(app, ["db", "inspect"])
    assert inspect_result.exit_code == 0, inspect_result.output
    assert (
        "config (3 rows): id:INTEGER, var:VARCHAR(255), value:TEXT"
        in inspect_result.output
    )
    assert "img (0 rows): id:INTEGER, path:TEXT, emb:BLOB" in inspect_result.output

    drop_without_yes = runner.invoke(app, ["db", "drop"])
    assert drop_without_yes.exit_code == 1

    drop_with_yes = runner.invoke(app, ["db", "drop", "--yes"])
    assert drop_with_yes.exit_code == 0, drop_with_yes.output
    assert "Dropped all tables" in drop_with_yes.output
