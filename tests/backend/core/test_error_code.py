"""Unit tests cho backend.app.core.error_code."""

from __future__ import annotations

import json

from pydantic import BaseModel

from backend.app.core.error_code import ErrorCode


class _ErrorHolder(BaseModel):
    error_code: ErrorCode


def test_all_required_error_codes_present() -> None:
    expected = {
        "UNKNOWN_ERROR": 500,
        "VALIDATION_ERROR": 422,
        "CONFIG_INVALID": 400,
        "API_KEY_MISSING": 401,
        "IMAGE_DIR_NOT_FOUND": 404,
        "UNSUPPORTED_IMAGE_TYPE": 415,
        "IMAGE_TOO_LARGE": 413,
        "IMAGE_ALREADY_EXISTS": 409,
        "IMAGE_NOT_FOUND": 404,
        "FILE_RENAME_FAILED": 500,
        "EMBEDDING_FAILED": 502,
        "VECTOR_STORE_ERROR": 500,
        "DATA_INTEGRITY_ERROR": 409,
    }
    assert {item.name for item in ErrorCode} == set(expected)
    for name, expected_status in expected.items():
        member = ErrorCode[name]
        assert member.code == name
        assert member.value == name
        assert member.status_code == expected_status
        assert isinstance(member.default_message, str)
        assert member.default_message.strip() != ""


def test_error_code_str_and_pydantic_serialization() -> None:
    code = ErrorCode.IMAGE_NOT_FOUND
    assert isinstance(code, str)
    assert code == "IMAGE_NOT_FOUND"

    holder = _ErrorHolder(error_code=code)
    serialized = json.loads(holder.model_dump_json())
    assert serialized == {"error_code": "IMAGE_NOT_FOUND"}
