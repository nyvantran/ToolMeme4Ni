"""Entry point khởi chạy ứng dụng ToolMeme từ mọi thư mục làm việc."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE_DIR: Path = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.app.app import ToolMemeApp
from src.app.config import AppConfig, get_default_config_path


def _configure_stdio_utf8() -> None:
    """Đảm bảo stdout/stderr hỗ trợ xuất tiếng Việt UTF-8 trên Windows."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Phân tích tham số dòng lệnh cho ToolMeme."""
    parser = argparse.ArgumentParser(
        prog="toolmeme",
        description="Ứng dụng quản lý kho ảnh meme tích hợp LangChain AI.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Kiểm tra nhanh cấu hình, database và thoát mà không mở giao diện Qt.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Đường dẫn tùy chọn tới file config.json.",
    )
    return parser.parse_args(argv)


def run_health_check(config_path: Path | None = None) -> int:
    """Kiểm tra nhanh cấu hình, đường dẫn và trạng thái database an toàn."""
    default_config_path = get_default_config_path()
    if config_path is None and not default_config_path.exists():
        cfg = AppConfig()
        resolved_config_path = f"{default_config_path} (chưa khởi tạo - dùng mặc định)"
        meme_count = 0
    else:
        app = ToolMemeApp(config_path=config_path)
        cfg = app.config
        resolved_config_path = str(app.config_manager.config_path)
        meme_count = len(app.list_memes())

    masked_key = cfg.masked_api_key() or "(chưa cấu hình)"
    print("ToolMeme Health Check")
    print(f"- Base directory : {BASE_DIR}")
    print(f"- Config path    : {resolved_config_path}")
    print(f"- Storage dir    : {cfg.storage_dir}")
    print(f"- Database path  : {cfg.db_path}")
    print(f"- Meme count     : {meme_count}")
    print(f"- API Key        : {masked_key}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Điểm khởi chạy chính của ứng dụng ToolMeme."""
    _configure_stdio_utf8()
    args = parse_args(argv)

    if args.check:
        return run_health_check(config_path=args.config)

    try:
        from PyQt6.QtWidgets import QApplication
        from src.ui.main_window import MainWindow
    except ImportError as exc:
        print(
            "Không thể khởi chạy giao diện Qt vì thiếu thư viện PyQt6.\n"
            "Vui lòng cài đặt các thư viện cần thiết bằng lệnh:\n"
            f"    pip install -r \"{BASE_DIR / 'requirements.txt'}\"\n"
            f"Chi tiết: {exc}",
            file=sys.stderr,
        )
        return 1

    app_backend = ToolMemeApp(config_path=args.config)
    qt_app = QApplication(sys.argv)
    window = MainWindow(app_backend)
    window.show()
    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
