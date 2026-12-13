"""Các widget giao diện tùy chỉnh cho ToolMeme."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.app.core.db import MemeRecord


class MemeCardWidget(QFrame):
    """Thẻ hiển thị thông tin tóm tắt và ảnh xem trước của một meme."""

    def __init__(
        self,
        record: MemeRecord,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.record = record
        self._init_ui()

    def _init_ui(self) -> None:
        """Khởi tạo bố cục hiển thị cho thẻ meme."""
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFrameShadow(QFrame.Shadow.Raised)

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(12)

        thumb_label = QLabel(self)
        thumb_label.setFixedSize(72, 72)
        thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        pixmap = QPixmap(str(self.record.file_path))
        if not pixmap.isNull():
            scaled = pixmap.scaled(
                72,
                72,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            thumb_label.setPixmap(scaled)
        else:
            thumb_label.setText(self.record.code)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)

        title_label = QLabel(
            f"<b>{self.record.code}</b> — {self.record.original_name}",
            self,
        )
        tags_text = ", ".join(self.record.tags) if self.record.tags else "(chưa có tag)"
        tags_label = QLabel(f"Tags: {tags_text}", self)
        desc_text = self.record.description or "(chưa có mô tả)"
        desc_label = QLabel(desc_text, self)
        desc_label.setWordWrap(True)

        info_layout.addWidget(title_label)
        info_layout.addWidget(tags_label)
        info_layout.addWidget(desc_label)

        root_layout.addWidget(thumb_label)
        root_layout.addLayout(info_layout, stretch=1)
