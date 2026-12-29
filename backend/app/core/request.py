"""Lớp cơ sở cho Request DTO và tham số truy vấn phân trang."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class BaseRequest(BaseModel):
    """Base DTO cho toàn bộ request đầu vào, cấm trường lạ và chuẩn hóa khoảng trắng."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    def to_params(self) -> dict[str, Any]:
        """Chuyển đổi request thành dictionary đã loại bỏ các trường mang giá trị None."""
        return self.model_dump(exclude_none=True)


class PaginationQuery(BaseRequest):
    """Tham số phân trang và sắp xếp chuẩn hóa."""

    page: int = Field(default=1, ge=1, description="Số trang (bắt đầu từ 1)")
    page_size: int = Field(default=20, ge=1, le=200, description="Số phần tử mỗi trang")
    sort_by: str | None = Field(default=None, description="Trường sắp xếp")
    sort_order: Literal["asc", "desc"] = Field(
        default="desc", description="Chiều sắp xếp"
    )

    @property
    def offset(self) -> int:
        """Tính vị trí bắt đầu (offset) phục vụ truy vấn dữ liệu."""
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        """Trả về số lượng bản ghi tối đa trên một trang."""
        return self.page_size
