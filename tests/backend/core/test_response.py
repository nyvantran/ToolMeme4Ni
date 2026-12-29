"""Unit tests cho backend.app.core.response."""

from __future__ import annotations

from backend.app.core.error_code import ErrorCode
from backend.app.core.response import APIResponse, PaginationMeta


def test_api_response_ok() -> None:
    resp = APIResponse.ok(data={"count": 3}, message="Success", status_code=201)
    assert resp.success is True
    assert resp.status_code == 201
    assert resp.error_code is None
    assert resp.message == "Success"
    assert resp.data == {"count": 3}
    assert resp.pagination is None


def test_api_response_paginate_empty_exact_and_partial() -> None:
    empty_meta = PaginationMeta.from_counts(total=0, page=1, page_size=10)
    assert empty_meta.total_pages == 0
    assert empty_meta.has_next is False
    assert empty_meta.has_prev is False

    exact_meta = PaginationMeta.from_counts(total=20, page=2, page_size=10)
    assert exact_meta.total_pages == 2
    assert exact_meta.has_next is False
    assert exact_meta.has_prev is True

    resp = APIResponse.paginate(items=["a", "b"], total=25, page=2, page_size=10)
    assert resp.success is True
    assert resp.data == ["a", "b"]
    assert resp.pagination is not None
    assert resp.pagination.total == 25
    assert resp.pagination.total_pages == 3
    assert resp.pagination.has_next is True
    assert resp.pagination.has_prev is True


def test_api_response_error_and_empty_message_preserved() -> None:
    default_err = APIResponse.error(ErrorCode.API_KEY_MISSING)
    assert default_err.success is False
    assert default_err.status_code == 401
    assert default_err.error_code == ErrorCode.API_KEY_MISSING
    assert default_err.message == ErrorCode.API_KEY_MISSING.default_message
    assert default_err.data is None

    custom_err = APIResponse.error(
        ErrorCode.CONFIG_INVALID,
        message="Invalid directory",
        status_code=422,
    )
    assert custom_err.status_code == 422
    assert custom_err.message == "Invalid directory"

    empty_msg_err = APIResponse.error(ErrorCode.UNKNOWN_ERROR, message="")
    assert empty_msg_err.message == ""


def test_api_response_json_roundtrip() -> None:
    original = APIResponse.paginate(items=[1, 2], total=5, page=1, page_size=2)
    raw_json = original.model_dump_json()
    restored = APIResponse[list[int]].model_validate_json(raw_json)
    assert restored == original
