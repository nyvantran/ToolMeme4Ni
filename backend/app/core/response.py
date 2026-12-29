"""Chuẩn hóa hợp đồng phản hồi APIResponse và siêu dữ liệu phân trang."""

from __future__ import annotations

import math
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.error_code import ErrorCode

T = TypeVar("T")
ItemT = TypeVar("ItemT")


class PaginationMeta(BaseModel):
    """Thông tin phân trang chuẩn hóa cho danh sách trả về."""

    model_config = ConfigDict(from_attributes=True)

    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int = Field(ge=0)
    total_pages: int = Field(ge=0)
    has_next: bool
    has_prev: bool

    @classmethod
    def from_counts(cls, *, total: int, page: int, page_size: int) -> PaginationMeta:
        """Tính toán siêu dữ liệu phân trang từ tổng số bản ghi và tham số trang."""
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return cls(
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1,
        )


class APIResponse(BaseModel, Generic[T]):
    """Hợp đồng phản hồi thống nhất giữa tầng API backend và UI."""

    model_config = ConfigDict(from_attributes=True)

    success: bool
    status_code: int = 200
    error_code: ErrorCode | None = None
    message: str = ""
    data: T | None = None
    pagination: PaginationMeta | None = None

    @classmethod
    def ok(
        cls,
        data: T | None = None,
        message: str = "OK",
        status_code: int = 200,
    ) -> APIResponse[T]:
        """Tạo phản hồi thành công với dữ liệu tùy chọn."""
        return cls(
            success=True,
            status_code=status_code,
            error_code=None,
            message=message,
            data=data,
            pagination=None,
        )

    @classmethod
    def paginate(
        cls,
        items: list[ItemT],
        *,
        total: int,
        page: int,
        page_size: int,
        message: str = "OK",
        status_code: int = 200,
    ) -> APIResponse[list[ItemT]]:
        """Tạo phản hồi thành công kèm thông tin phân trang."""
        pagination = PaginationMeta.from_counts(
            total=total, page=page, page_size=page_size
        )
        return APIResponse[list[ItemT]](
            success=True,
            status_code=status_code,
            error_code=None,
            message=message,
            data=items,
            pagination=pagination,
        )

    @classmethod
    def error(
        cls,
        error_code: ErrorCode = ErrorCode.UNKNOWN_ERROR,
        message: str | None = None,
        status_code: int | None = None,
    ) -> APIResponse[None]:
        """Tạo phản hồi lỗi chuẩn hóa từ ErrorCode."""
        resolved_message = (
            message if message is not None else error_code.default_message
        )
        resolved_status = (
            status_code if status_code is not None else error_code.status_code
        )
        return APIResponse[None](
            success=False,
            status_code=resolved_status,
            error_code=error_code,
            message=resolved_message,
            data=None,
            pagination=None,
        )
