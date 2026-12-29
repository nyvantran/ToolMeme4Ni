"""ORM model cho bảng cấu hình động `config`."""

from __future__ import annotations

from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base


class Config(Base):
    """Lưu trữ các cặp biến cấu hình (`var`, `value`) trong SQLite."""

    __tablename__ = "config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    var: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
        index=True,
        comment="Tên biến cấu hình",
    )
    value: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Giá trị biến cấu hình",
    )

    def __repr__(self) -> str:
        """Trả về biểu diễn an toàn, không in giá trị config để tránh lộ thông tin nhạy cảm."""
        return f"Config(id={self.id!r}, var={self.var!r})"
