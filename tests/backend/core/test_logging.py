"""Unit tests cho backend.app.core.logging."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
from pydantic import SecretStr

from backend.app.core.config import Settings
from backend.app.core.logging import (
    LOG_FILENAME,
    REDACTED,
    SecretRedactingFilter,
    get_logger,
    setup_logging,
    shutdown_logging,
)


def test_dev_logging_uses_colored_console_at_debug(
    capsys: pytest.CaptureFixture[str],
) -> None:
    cfg = Settings(env="dev", log_level=None)
    setup_logging(cfg)
    log = get_logger("test.dev")
    log.debug("hello dev debug")

    captured = capsys.readouterr()
    assert "hello dev debug" in captured.err
    assert "\033[" in captured.err


def test_prod_logging_writes_json_file_at_info_and_drops_debug(tmp_path: Path) -> None:
    log_dir = tmp_path / "prod_logs"
    cfg = Settings(env="prod", log_dir=log_dir, api_key="AIzaProdSecretKey1234567890")
    setup_logging(cfg)
    log = get_logger("test.prod")

    log.debug("should not be logged")
    log.info("prod event with key AIzaProdSecretKey1234567890")

    root = logging.getLogger()
    assert any(isinstance(h, RotatingFileHandler) for h in root.handlers)

    shutdown_logging()

    log_file = log_dir / LOG_FILENAME
    assert log_file.exists()
    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "test.prod"
    assert REDACTED in parsed["message"]
    assert "AIzaProdSecretKey1234567890" not in parsed["message"]
    assert parsed["timestamp"].endswith("Z")


def test_secret_redacting_filter_masks_patterns_extra_and_exceptions(
    tmp_path: Path,
) -> None:
    known_secret = "my-custom-raw-secret-token"
    log_dir = tmp_path / "redact_logs"
    cfg = Settings(env="prod", log_dir=log_dir, api_key=known_secret)
    setup_logging(cfg)
    log = get_logger("test.redact")

    try:
        raise ValueError(f"failed with sk-1234567890abcdef and {known_secret}")
    except ValueError:
        log.exception(
            "auth Bearer tok999 token=abc123 AIzaSyD1234567890123456 SecretStr('hidden')",
            extra={"api_key": "plaintext", "authorization": "Bearer xyz", "safe": "ok"},
        )

    shutdown_logging()

    content = (log_dir / LOG_FILENAME).read_text(encoding="utf-8")
    assert known_secret not in content
    assert "sk-1234567890abcdef" not in content
    assert "tok999" not in content
    assert "abc123" not in content
    assert "AIzaSyD1234567890123456" not in content
    assert "hidden" not in content

    record = logging.makeLogRecord(
        {
            "name": "test",
            "levelno": logging.INFO,
            "levelname": "INFO",
            "msg": "msg",
            "args": (),
            "api_key": SecretStr("top-secret"),
            "custom_note": "Bearer secretToken123",
        }
    )
    redactor = SecretRedactingFilter()
    assert redactor.filter(record) is True
    assert record.__dict__["api_key"] == REDACTED
    assert record.__dict__["custom_note"] == f"Bearer {REDACTED}"


def test_repeated_setup_logging_no_duplicate_handlers_and_clean_shutdown(
    tmp_path: Path,
) -> None:
    root = logging.getLogger()
    baseline_count = len(root.handlers)

    cfg = Settings(env="prod", log_dir=tmp_path / "logs")
    setup_logging(cfg)
    first_count = len(root.handlers)
    assert first_count == baseline_count + 1
    assert sum(isinstance(h, RotatingFileHandler) for h in root.handlers) == 1

    setup_logging(cfg)
    second_count = len(root.handlers)
    assert second_count == first_count
    assert sum(isinstance(h, RotatingFileHandler) for h in root.handlers) == 1

    shutdown_logging()
    assert len(root.handlers) == baseline_count
    assert not any(isinstance(h, RotatingFileHandler) for h in root.handlers)
