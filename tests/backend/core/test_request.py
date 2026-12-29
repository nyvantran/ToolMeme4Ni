"""Unit tests cho backend.app.core.request."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.app.core.request import BaseRequest, PaginationQuery


class _SampleRequest(BaseRequest):
    query: str
    tag: str | None = None


def test_base_request_forbids_extra_and_strips_whitespace() -> None:
    req = _SampleRequest(query="  meo cuoi  ", tag=None)
    assert req.query == "meo cuoi"
    assert req.to_params() == {"query": "meo cuoi"}

    with pytest.raises(ValidationError):
        _SampleRequest.model_validate({"query": "hello", "unexpected": 123})


def test_pagination_query_defaults_bounds_and_properties() -> None:
    default_q = PaginationQuery()
    assert default_q.page == 1
    assert default_q.page_size == 20
    assert default_q.sort_by is None
    assert default_q.sort_order == "desc"
    assert default_q.offset == 0
    assert default_q.limit == 20
    assert default_q.to_params() == {"page": 1, "page_size": 20, "sort_order": "desc"}

    paged = PaginationQuery(
        page=3, page_size=25, sort_by="  created_at ", sort_order="asc"
    )
    assert paged.sort_by == "created_at"
    assert paged.offset == 50
    assert paged.limit == 25

    with pytest.raises(ValidationError):
        PaginationQuery(page=0)
    with pytest.raises(ValidationError):
        PaginationQuery(page_size=0)
    with pytest.raises(ValidationError):
        PaginationQuery(page_size=201)
