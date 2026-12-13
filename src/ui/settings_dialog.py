"""Hộp thoại cấu hình động (API Key, thư mục kho ảnh, đường dẫn database)."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.app.app import ToolMemeApp


class SettingsDialog(QDialog):
    """Giao diện chỉnh sửa và lưu lại cấu hình ứng dụng ToolMeme."""

    def __init__(
        self,
        app: ToolMemeApp,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app
        self.setWindowTitle("Cài đặt ToolMeme")
        self.setMinimumWidth(520)
        self._init_ui()
        self._load_current_values()

    def _init_ui(self) -> None:
        """Tạo các trường nhập liệu và nút chọn đường dẫn."""
        main_layout = QVBoxLayout(self)
        form_layout = QFormLayout()

        self.api_key_input = QLineEdit(self)
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("Nhập API Key cho LangChain...")

        self.provider_input = QComboBox(self)
        self.provider_input.addItems(["gemini", "openai"])

        self.model_input = QLineEdit(self)
        self.model_input.setPlaceholderText("Ví dụ: gemini-2.0-flash")

        self.storage_dir_input = QLineEdit(self)
        storage_browse_btn = QPushButton("Chọn...", self)
        storage_browse_btn.clicked.connect(self._browse_storage_dir)
        storage_row = QHBoxLayout()
        storage_row.addWidget(self.storage_dir_input)
        storage_row.addWidget(storage_browse_btn)

        self.db_path_input = QLineEdit(self)
        db_browse_btn = QPushButton("Chọn...", self)
        db_browse_btn.clicked.connect(self._browse_db_path)
        db_row = QHBoxLayout()
        db_row.addWidget(self.db_path_input)
        db_row.addWidget(db_browse_btn)

        form_layout.addRow("API Key:", self.api_key_input)
        form_layout.addRow("AI Provider:", self.provider_input)
        form_layout.addRow("AI Model:", self.model_input)
        form_layout.addRow("Thư mục kho ảnh:", storage_row)
        form_layout.addRow("File Database:", db_row)

        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        button_box.accepted.connect(self._save_settings)
        button_box.rejected.connect(self.reject)

        main_layout.addLayout(form_layout)
        main_layout.addWidget(button_box)

    def _load_current_values(self) -> None:
        """Điền cấu hình hiện tại vào các ô nhập liệu."""
        cfg = self._app.config
        self.api_key_input.setText(cfg.api_key)
        index = self.provider_input.findText(cfg.ai_provider)
        if index >= 0:
            self.provider_input.setCurrentIndex(index)
        self.model_input.setText(cfg.ai_model)
        self.storage_dir_input.setText(str(cfg.storage_dir))
        self.db_path_input.setText(str(cfg.db_path))

    def _browse_storage_dir(self) -> None:
        """Mở hộp thoại chọn thư mục lưu kho ảnh."""
        selected = QFileDialog.getExistingDirectory(
            self,
            "Chọn thư mục lưu kho ảnh meme",
            self.storage_dir_input.text().strip() or str(Path.home()),
        )
        if selected:
            self.storage_dir_input.setText(str(Path(selected)))

    def _browse_db_path(self) -> None:
        """Mở hộp thoại chọn đường dẫn file SQLite database."""
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Chọn file cơ sở dữ liệu SQLite",
            self.db_path_input.text().strip() or str(Path.home() / "toolmeme.db"),
            "SQLite Database (*.db *.sqlite *.sqlite3);;All Files (*)",
        )
        if selected:
            self.db_path_input.setText(str(Path(selected)))

    def _save_settings(self) -> None:
        """Lưu cấu hình mới và tự động nạp lại các thành phần backend."""
        storage_text = self.storage_dir_input.text().strip()
        db_text = self.db_path_input.text().strip()

        if not storage_text or not db_text:
            QMessageBox.warning(
                self,
                "Thiếu thông tin",
                "Đường dẫn thư mục kho ảnh và file Database không được để trống.",
            )
            return

        try:
            self._app.update_config(
                api_key=self.api_key_input.text().strip(),
                ai_provider=self.provider_input.currentText(),
                ai_model=self.model_input.text().strip() or "gemini-2.0-flash",
                storage_dir=Path(storage_text),
                db_path=Path(db_text),
            )
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Lỗi lưu cấu hình",
                f"Không thể lưu hoặc áp dụng cấu hình: {exc}",
            )
            return

        QMessageBox.information(
            self,
            "Thành công",
            "Đã lưu cấu hình và nạp lại các thành phần liên quan.",
        )
        self.accept()
