"""Cửa sổ chính của ứng dụng Desktop ToolMeme."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QThreadPool
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.app.app import ToolMemeApp
from src.app.core.db import MemeRecord
from src.ui.settings_dialog import SettingsDialog
from src.ui.widgets import MemeCardWidget
from src.ui.workers import FunctionWorker


class MainWindow(QMainWindow):
    """Giao diện chính để tìm kiếm, thêm ảnh và quản lý cấu hình ToolMeme."""

    def __init__(
        self,
        app: ToolMemeApp,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app
        self.thread_pool = QThreadPool.globalInstance()
        self.setWindowTitle("ToolMeme — Quản lý kho ảnh Meme")
        self.resize(860, 600)
        self._init_ui()
        self._refresh_memes()

    def _init_ui(self) -> None:
        """Thiết lập thanh công cụ, vùng danh sách meme và thanh trạng thái."""
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)

        root_layout = QVBoxLayout(central_widget)
        toolbar_layout = QHBoxLayout()

        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText("Tìm kiếm theo mã, tên, tags hoặc mô tả...")
        self.search_input.returnPressed.connect(self._on_search)

        search_btn = QPushButton("Tìm kiếm", self)
        search_btn.clicked.connect(self._on_search)

        add_btn = QPushButton("Thêm ảnh", self)
        add_btn.clicked.connect(self._on_add_images)

        settings_btn = QPushButton("Cài đặt", self)
        settings_btn.clicked.connect(self._on_open_settings)

        toolbar_layout.addWidget(self.search_input, stretch=1)
        toolbar_layout.addWidget(search_btn)
        toolbar_layout.addWidget(add_btn)
        toolbar_layout.addWidget(settings_btn)

        self.cards_container = QWidget(self)
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.addStretch()

        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        scroll_area.setWidget(self.cards_container)

        root_layout.addLayout(toolbar_layout)
        root_layout.addWidget(scroll_area, stretch=1)

        self.statusBar().showMessage("Sẵn sàng")

    def _run_async(
        self,
        fn: object,
        on_success: object,
        *args: object,
    ) -> None:
        """Thực thi tác vụ backend trên QThreadPool để giữ UI luôn mượt."""
        worker = FunctionWorker(fn, *args)  # type: ignore[arg-type]
        worker.signals.finished.connect(on_success)  # type: ignore[arg-type]
        worker.signals.error.connect(self._on_worker_error)
        self.thread_pool.start(worker)

    def _on_worker_error(self, message: str) -> None:
        """Hiển thị thông báo thân thiện khi tác vụ nền gặp lỗi."""
        self.statusBar().showMessage("Đã xảy ra lỗi")
        QMessageBox.warning(self, "Thông báo lỗi", message)

    def _refresh_memes(self, query: str = "") -> None:
        """Tải danh sách meme trên luồng phụ."""
        self.statusBar().showMessage("Đang tải danh sách meme...")
        self._run_async(self._app.search_memes, self._render_memes, query)

    def _render_memes(self, records: list[MemeRecord]) -> None:
        """Cập nhật danh sách thẻ meme trên giao diện."""
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()

        for record in records:
            card = MemeCardWidget(record, self.cards_container)
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)

        self.statusBar().showMessage(f"Tổng cộng: {len(records)} meme")

    def _on_search(self) -> None:
        """Xử lý sự kiện tìm kiếm meme."""
        self._refresh_memes(self.search_input.text().strip())

    def _on_add_images(self) -> None:
        """Cho phép chọn nhiều file ảnh và đưa vào kho bằng luồng nền."""
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn ảnh meme để thêm vào kho",
            str(Path.home()),
            "Ảnh Meme (*.png *.jpg *.jpeg *.gif *.webp);;All Files (*)",
        )
        if not files:
            return

        paths = [Path(item) for item in files]
        self.statusBar().showMessage(f"Đang xử lý {len(paths)} ảnh...")

        def _add_batch(image_paths: list[Path]) -> list[MemeRecord]:
            added: list[MemeRecord] = []
            for path in image_paths:
                added.append(self._app.add_meme(path))
            return added

        def _on_added(added: list[MemeRecord]) -> None:
            self.statusBar().showMessage(f"Đã thêm {len(added)} meme mới.")
            self._refresh_memes(self.search_input.text().strip())

        self._run_async(_add_batch, _on_added, paths)

    def _on_open_settings(self) -> None:
        """Mở hộp thoại cấu hình và tải lại danh sách sau khi lưu."""
        dialog = SettingsDialog(self._app, self)
        if dialog.exec():
            self._refresh_memes(self.search_input.text().strip())
