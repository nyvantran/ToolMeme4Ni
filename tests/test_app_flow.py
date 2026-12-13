"""Kiểm thử luồng nghiệp vụ chính: thêm ảnh, đổi mã, lưu DB, rollback và reload config."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.app.app import ToolMemeApp
from src.app.config import AppConfig, ConfigManager
from src.app.core.db import DatabaseError
from src.app.core.img_process import ImageProcessError
from src.app.core.tool import MemeTools


class TestToolMemeAppFlow(unittest.TestCase):
    """Kiểm thử tích hợp end-to-end cho ToolMemeApp."""

    def _create_app(self, root: Path) -> ToolMemeApp:
        config_path = root / "config.json"
        ConfigManager(config_path).save(
            AppConfig(
                storage_dir=root / "kho ảnh meme",
                db_path=root / "dữ liệu" / "toolmeme.db",
            )
        )
        return ToolMemeApp(config_path=config_path)

    def test_add_and_search_meme_utf8_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = self._create_app(root)

            source_dir = root / "Thư mục nguồn"
            source_dir.mkdir(parents=True, exist_ok=True)
            source_file = source_dir / "ảnh meme vui.png"
            source_file.write_bytes(b"\x89PNG\r\n\x1a\nfake-png-content")

            record = app.add_meme(
                source_file,
                tags="vui nhộn, hài hước, vui nhộn",
                description="Ảnh mèo cười",
            )

            expected_path = app.config.storage_dir / "me0001.png"
            self.assertEqual(record.code, "me0001")
            self.assertEqual(record.original_name, "ảnh meme vui.png")
            self.assertEqual(record.file_path, expected_path)
            self.assertTrue(expected_path.is_file())
            self.assertTrue(source_file.is_file())
            self.assertEqual(record.tags, ["vui nhộn", "hài hước"])

            self.assertEqual(len(app.search_memes("me0001")), 1)
            self.assertEqual(len(app.search_memes("ảnh meme")), 1)
            self.assertEqual(len(app.search_memes("HÀI HƯỚC")), 1)
            self.assertIsNotNone(app.get_meme("me0001"))

    def test_reject_invalid_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = self._create_app(root)

            invalid_file = root / "not_an_image.txt"
            invalid_file.write_text("hello", encoding="utf-8")

            with self.assertRaises(ImageProcessError):
                app.add_meme(invalid_file)

            self.assertEqual(app.list_memes(), [])
            self.assertFalse(app.config.storage_dir.exists())

    def test_rollback_when_db_insert_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = self._create_app(root)

            source_copy = root / "copy_fail.jpg"
            source_copy.write_bytes(b"fake-jpg")

            with patch.object(
                app.db,
                "insert_meme",
                side_effect=DatabaseError("Simulated DB failure"),
            ):
                with self.assertRaises(DatabaseError):
                    app.add_meme(source_copy, move_file=False)

            self.assertEqual(list(app.config.storage_dir.iterdir()), [])
            self.assertTrue(source_copy.is_file())

            source_move = root / "move_fail.webp"
            source_move.write_bytes(b"fake-webp")

            with patch.object(
                app.db,
                "insert_meme",
                side_effect=DatabaseError("Simulated DB failure"),
            ):
                with self.assertRaises(DatabaseError):
                    app.add_meme(source_move, move_file=True)

            self.assertEqual(list(app.config.storage_dir.iterdir()), [])
            self.assertTrue(source_move.is_file())

    def test_dynamic_config_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = self._create_app(root)

            img1 = root / "meme1.png"
            img1.write_bytes(b"img1")
            first_record = app.add_meme(img1)
            self.assertEqual(first_record.code, "me0001")

            new_storage = root / "kho mới"
            new_db = root / "db mới" / "memes_v2.db"
            app.update_config(storage_dir=new_storage, db_path=new_db)

            self.assertEqual(app.config.storage_dir, new_storage)
            self.assertEqual(app.config.db_path, new_db)
            self.assertEqual(app.list_memes(), [])

            img2 = root / "meme2.gif"
            img2.write_bytes(b"img2")
            second_record = app.add_meme(img2)

            self.assertEqual(second_record.code, "me0001")
            self.assertTrue((new_storage / "me0001.gif").is_file())
            self.assertTrue(app.delete_meme("me0001", delete_file=True))
            self.assertFalse((new_storage / "me0001.gif").exists())

    def test_meme_tools_scan_and_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.png").write_bytes(b"1")
            (root / "b.txt").write_bytes(b"2")
            sub = root / "sub"
            sub.mkdir()
            (sub / "c.webp").write_bytes(b"3")

            flat = MemeTools.scan_directory_for_images(root, recursive=False)
            deep = MemeTools.scan_directory_for_images(root, recursive=True)

            self.assertEqual([p.name for p in flat], ["a.png"])
            self.assertEqual([p.name for p in deep], ["a.png", "c.webp"])
            self.assertEqual(MemeTools.format_file_size(512), "512 B")
            self.assertEqual(MemeTools.format_file_size(2048), "2.0 KB")


if __name__ == "__main__":
    unittest.main()
