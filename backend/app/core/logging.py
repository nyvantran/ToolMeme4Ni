"""Cấu hình logging đa môi trường (dev/prod/test) kèm bộ lọc che dấu thông tin nhạy cảm."""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
from collections.abc import Iterable
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any

from pydantic import SecretStr

from backend.app.core.config import Settings, get_settings

REDACTED = "***REDACTED***"
LOG_FILENAME = "toolmeme.log"
DEFAULT_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_BACKUP_COUNT = 5

_STANDARD_RECORD_ATTRS: frozenset[str] = frozenset(
    logging.makeLogRecord({}).__dict__.keys()
) | {
    "message",
    "asctime",
}

_SENSITIVE_EXTRA_TOKENS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "token",
    "password",
    "passwd",
    "authorization",
    "credential",
)

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9\-._~+/]+=*)"), rf"\g<1>{REDACTED}"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{16,}\b"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9\-_]{12,}\b"), REDACTED),
    (
        re.compile(
            r"(?i)\b((?:api[_-]?key|secret|token|password|passwd|authorization)\s*[=:]\s*)"
            r"(['\"]?)([^\s,'\";&]+)\2"
        ),
        rf"\g<1>\g<2>{REDACTED}\g<2>",
    ),
    (re.compile(r"SecretStr\(['\"][^'\"]*['\"]\)"), f"SecretStr('{REDACTED}')"),
)


def _is_sensitive_attr_name(name: str) -> bool:
    lowered = name.lower()
    return any(token in lowered for token in _SENSITIVE_EXTRA_TOKENS)


class SecretRedactingFilter(logging.Filter):
    """Bộ lọc log tự động che dấu API key, token và các trường extra nhạy cảm."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets: tuple[str, ...] = tuple(
            sorted(
                {s.strip() for s in secrets if s and s.strip()}, key=len, reverse=True
            )
        )

    def redact_text(self, text: str) -> str:
        """Che dấu các bí mật đã biết và các mẫu token nhạy cảm trong chuỗi văn bản."""
        result = text
        for secret in self._secrets:
            if secret in result:
                result = result.replace(secret, REDACTED)
        for pattern, replacement in _SENSITIVE_PATTERNS:
            result = pattern.sub(replacement, result)
        return result

    def filter(self, record: logging.LogRecord) -> bool:
        """Che dấu thông điệp log, extra attributes và exc_text trước khi xuất."""
        if record.args:
            try:
                formatted_msg = record.getMessage()
            except Exception:
                formatted_msg = str(record.msg)
            record.msg = self.redact_text(formatted_msg)
            record.args = None
        elif isinstance(record.msg, str):
            record.msg = self.redact_text(record.msg)

        if isinstance(record.exc_text, str):
            record.exc_text = self.redact_text(record.exc_text)

        for key, value in list(record.__dict__.items()):
            if key in _STANDARD_RECORD_ATTRS:
                continue
            if _is_sensitive_attr_name(key) or isinstance(value, SecretStr):
                record.__dict__[key] = REDACTED
            elif isinstance(value, str):
                record.__dict__[key] = self.redact_text(value)

        return True


class ColoredConsoleFormatter(logging.Formatter):
    """Formatter console có màu ANSI nhẹ cho môi trường dev (không import thư viện nặng)."""

    _RESET = "\033[0m"
    _LEVEL_COLORS: dict[int, str] = {
        logging.DEBUG: "\033[36m",
        logging.INFO: "\033[32m",
        logging.WARNING: "\033[33m",
        logging.ERROR: "\033[31m",
        logging.CRITICAL: "\033[1;31m",
    }

    def __init__(self, *, redactor: SecretRedactingFilter | None = None) -> None:
        super().__init__(datefmt="%Y-%m-%d %H:%M:%S")
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        timestamp = self.formatTime(record, self.datefmt)
        color = self._LEVEL_COLORS.get(record.levelno, "")
        level_label = (
            f"{color}{record.levelname:<8}{self._RESET}" if color else record.levelname
        )
        message = record.getMessage()
        if self._redactor is not None:
            message = self._redactor.redact_text(message)

        rendered = f"{timestamp} | {level_label} | {record.name} | {message}"
        if record.exc_info:
            exc_text = self.formatException(record.exc_info)
            if self._redactor is not None:
                exc_text = self._redactor.redact_text(exc_text)
            rendered = f"{rendered}\n{exc_text}"
        return rendered


class JsonLogFormatter(logging.Formatter):
    """Formatter JSON một dòng cho môi trường production."""

    def __init__(self, *, redactor: SecretRedactingFilter | None = None) -> None:
        super().__init__()
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if self._redactor is not None:
            message = self._redactor.redact_text(message)

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
            "module": record.module,
            "funcName": record.funcName,
            "line": record.lineno,
        }

        if record.exc_info:
            exc_text = self.formatException(record.exc_info)
            if self._redactor is not None:
                exc_text = self._redactor.redact_text(exc_text)
            payload["exception"] = exc_text

        return json.dumps(payload, ensure_ascii=False)


_LOGGING_LOCK = threading.RLock()
_MANAGED_HANDLERS: list[logging.Handler] = []


def shutdown_logging() -> None:
    """Đóng và gỡ bỏ an toàn các handler do module logging.py quản lý."""
    with _LOGGING_LOCK:
        root_logger = logging.getLogger()
        for handler in list(_MANAGED_HANDLERS):
            try:
                root_logger.removeHandler(handler)
                handler.flush()
            except Exception:
                pass
            finally:
                try:
                    handler.close()
                except Exception:
                    pass
        _MANAGED_HANDLERS.clear()


def setup_logging(
    settings: Settings | None = None, *, force: bool = True
) -> logging.Logger:
    """Cấu hình logging theo môi trường (dev/prod/test) và trả về root logger."""
    cfg = settings or get_settings()

    with _LOGGING_LOCK:
        root_logger = logging.getLogger()
        if _MANAGED_HANDLERS and not force:
            return root_logger

        shutdown_logging()

        secrets = (
            [cfg.api_key.get_secret_value()] if cfg.has_api_key and cfg.api_key else []
        )
        redactor = SecretRedactingFilter(secrets=secrets)
        level = getattr(logging, cfg.effective_log_level, logging.INFO)

        handler: logging.Handler
        if cfg.env == "prod":
            log_dir = cfg.log_dir or (cfg.data_dir / "logs")
            log_dir.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                filename=log_dir / LOG_FILENAME,
                maxBytes=DEFAULT_MAX_BYTES,
                backupCount=DEFAULT_BACKUP_COUNT,
                encoding="utf-8",
            )
            handler.setFormatter(JsonLogFormatter(redactor=redactor))
        elif cfg.env == "dev":
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(ColoredConsoleFormatter(redactor=redactor))
        else:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
                )
            )

        handler.setLevel(level)
        handler.addFilter(redactor)
        root_logger.setLevel(level)
        root_logger.addHandler(handler)
        _MANAGED_HANDLERS.append(handler)
        return root_logger


def get_logger(name: str) -> logging.Logger:
    """Lấy logger theo tên module."""
    return logging.getLogger(name)
