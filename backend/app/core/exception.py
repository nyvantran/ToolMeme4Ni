"""Ngoại lệ nghiệp vụ và bộ chuyển đổi ngoại lệ tập trung sang APIResponse."""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import wraps
from typing import Any, ParamSpec, TypeVar

from pydantic import ValidationError

from backend.app.core.error_code import ErrorCode
from backend.app.core.response import APIResponse

P = ParamSpec("P")
T = TypeVar("T")

logger = logging.getLogger(__name__)


class AppException(Exception):
    """Ngoại lệ nghiệp vụ chuẩn hóa gắn với ErrorCode."""

    def __init__(
        self,
        error_code: ErrorCode = ErrorCode.UNKNOWN_ERROR,
        message: str | None = None,
        status_code: int | None = None,
        cause: Exception | None = None,
    ) -> None:
        self.error_code = error_code
        self.message = message if message is not None else error_code.default_message
        self.status_code = (
            status_code if status_code is not None else error_code.status_code
        )
        self.cause = cause
        super().__init__(self.message)

    def to_response(self) -> APIResponse[None]:
        """Chuyển đổi ngoại lệ thành APIResponse lỗi an toàn."""
        return APIResponse.error(
            error_code=self.error_code,
            message=self.message,
            status_code=self.status_code,
        )


def _is_sqlalchemy_integrity_error(exc: Exception) -> bool:
    """Kiểm tra IntegrityError của SQLAlchemy mà không cần import thư viện ở mức module."""
    return any(
        cls.__name__ == "IntegrityError" and cls.__module__.startswith("sqlalchemy")
        for cls in type(exc).__mro__
    )


def _format_validation_error(exc: ValidationError) -> str:
    """Tạo thông điệp lỗi kiểm tra dữ liệu an toàn, tuyệt đối không kèm giá trị input."""
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ()))
        msg = str(err.get("msg", "Invalid value"))
        parts.append(f"{loc}: {msg}" if loc else msg)
    if not parts:
        return ErrorCode.VALIDATION_ERROR.default_message
    return "; ".join(parts)


def exception_to_response(
    exc: Exception,
    *,
    logger_instance: logging.Logger | None = None,
) -> APIResponse[None]:
    """Chuyển đổi mọi ngoại lệ thành APIResponse.error đồng nhất và bảo mật."""
    log = logger_instance or logger

    if isinstance(exc, AppException):
        if exc.status_code >= 500:
            log.error(
                "AppException [%s] (%s): %s",
                exc.error_code.code,
                exc.status_code,
                exc.message,
                exc_info=exc.cause,
            )
        else:
            log.warning(
                "AppException [%s] (%s): %s",
                exc.error_code.code,
                exc.status_code,
                exc.message,
            )
        return exc.to_response()

    if isinstance(exc, ValidationError):
        safe_message = _format_validation_error(exc)
        log.warning("ValidationError: %s", safe_message)
        return APIResponse.error(
            error_code=ErrorCode.VALIDATION_ERROR,
            message=safe_message,
        )

    if _is_sqlalchemy_integrity_error(exc):
        log.error("SQLAlchemy IntegrityError encountered", exc_info=exc)
        return APIResponse.error(error_code=ErrorCode.DATA_INTEGRITY_ERROR)

    log.exception("Unhandled exception in backend API", exc_info=exc)
    return APIResponse.error(error_code=ErrorCode.UNKNOWN_ERROR)


def handle_api_exceptions(
    func: Callable[P, APIResponse[T]],
) -> Callable[P, APIResponse[Any]]:
    """Decorator bọc hàm API để bắt và chuẩn hóa mọi ngoại lệ thành APIResponse."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> APIResponse[Any]:
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            return exception_to_response(exc)

    return wrapper
