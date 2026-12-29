"""Cấu hình fixture cô lập môi trường cho toàn bộ bộ kiểm thử ToolMeme."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from backend.app.core.config import clear_settings_cache
from backend.app.core.logging import shutdown_logging


@pytest.fixture(autouse=True)
def isolated_core_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Path]:
    """Cô lập biến môi trường, tệp cấu hình, thư mục dữ liệu và cache cho mỗi test case."""
    for key in list(os.environ):
        if key.startswith("IMGSEARCH_") or key == "GOOGLE_API_KEY":
            monkeypatch.delenv(key, raising=False)

    monkeypatch.setenv("IMGSEARCH_ENV", "test")
    monkeypatch.setenv("IMGSEARCH_ENV_FILE", "")
    monkeypatch.setenv("IMGSEARCH_CONFIG_FILE", str(tmp_path / "config.env"))
    monkeypatch.setenv("IMGSEARCH_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("IMGSEARCH_IMAGE_DIR", str(tmp_path / "images"))
    monkeypatch.setenv("IMGSEARCH_SYNC_WORKER_MODE", "true")

    clear_settings_cache()
    shutdown_logging()
    try:
        yield tmp_path
    finally:
        shutdown_logging()
        clear_settings_cache()
