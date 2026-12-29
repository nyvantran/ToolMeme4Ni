"""Unit tests cho backend.app.core.exception."""

from __future__ import annotations

import logging

import pytest
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import IntegrityError

from backend.app.core.error_code import ErrorCode
from backend.app.core.exception import (
    AppException,
    exception_to_response,
    handle_api_exceptions,
)
from backend.app.core.response import APIResponse


class _SecretPayload(BaseModel):
    api_key: str = Field(min_length=32)


def test_app_exception_to_response_and_cause_hidden() -> None:
    cause = RuntimeError("sensitive internal connection string")
    exc = AppException(
        error_code=ErrorCode.EMBEDDING_FAILED,
        message="Không thể nhúng ảnh",
        cause=cause,
    )
    resp = exc.to_response()
    assert resp.success is False
    assert resp.error_code == ErrorCode.EMBEDDING_FAILED
    assert resp.status_code == 502
    assert resp.message == "Không thể nhúng ảnh"
    assert "sensitive" not in resp.message


def test_exception_to_response_validation_error_never_leaks_input(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_input = "sk-secret1234567890"
    with pytest.raises(ValidationError) as exc_info:
        _SecretPayload(api_key=secret_input)

    with caplog.at_level(logging.WARNING):
        resp = exception_to_response(exc_info.value)

    assert resp.success is False
    assert resp.error_code == ErrorCode.VALIDATION_ERROR
    assert resp.status_code == 422
    assert "api_key" in resp.message
    assert secret_input not in resp.message


def test_exception_to_response_integrity_and_unknown_errors() -> None:
    integrity_exc = IntegrityError(
        "INSERT INTO images ...", {}, Exception("UNIQUE constraint")
    )
    integrity_resp = exception_to_response(integrity_exc)
    assert integrity_resp.success is False
    assert integrity_resp.error_code == ErrorCode.DATA_INTEGRITY_ERROR
    assert integrity_resp.status_code == 409

    unknown_exc = RuntimeError("internal secret db detail")
    unknown_resp = exception_to_response(unknown_exc)
    assert unknown_resp.success is False
    assert unknown_resp.error_code == ErrorCode.UNKNOWN_ERROR
    assert unknown_resp.status_code == 500
    assert "internal secret db detail" not in unknown_resp.message
    assert unknown_resp.message == ErrorCode.UNKNOWN_ERROR.default_message


def test_handle_api_exceptions_decorator() -> None:
    @handle_api_exceptions
    def happy_fn(value: int) -> APIResponse[int]:
        return APIResponse.ok(data=value * 2)

    @handle_api_exceptions
    def failing_fn() -> APIResponse[int]:
        raise AppException(ErrorCode.IMAGE_NOT_FOUND, message="Không thấy ảnh IMG_01")

    ok_resp = happy_fn(5)
    assert ok_resp.success is True
    assert ok_resp.data == 10

    err_resp = failing_fn()
    assert err_resp.success is False
    assert err_resp.error_code == ErrorCode.IMAGE_NOT_FOUND
    assert err_resp.message == "Không thấy ảnh IMG_01"
