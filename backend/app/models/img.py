"""ORM model cho bảng ảnh và vector nhúng `img`."""

from __future__ import annotations

from sqlalchemy import Integer, LargeBinary, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base


class Img(Base):
    """Lưu trữ đường dẫn tương đối và vector nhúng BLOB của từng ảnh."""

    __tablename__ = "img"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    path: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        unique=True,
        index=True,
        comment="Đường dẫn tương đối của ảnh",
    )
    emb: Mapped[bytes | None] = mapped_column(
        LargeBinary,
        nullable=True,
        comment="Vector nhúng dạng binary BLOB cho sqlite-vector",
    )

    def __repr__(self) -> str:
        """Trả về biểu diễn ngắn gọn kèm độ dài byte của embedding."""
        emb_len = len(self.emb) if self.emb is not None else None
        return f"Img(id={self.id!r}, path={self.path!r}, emb_bytes={emb_len!r})"
