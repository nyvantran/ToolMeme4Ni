"""Kiểm thử quản lý cấu hình động và bảo mật API key."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.app.config import AppConfig, ConfigManager, get_base_dir
from src.app.core.ai import AIService


class TestConfigManager(unittest.TestCase):
    """Kiểm tra đọc, ghi, cập nhật và che giấu API key trong cấu hình."""

    def test_get_base_dir_points_to_project_root(self) -> None:
        base_dir = get_base_dir()
        self.assertTrue((base_dir / "AGENTS.md").is_file())
        self.assertTrue((base_dir / "main.py").is_file())

    def test_load_creates_default_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "cấu hình" / "config.json"
            manager = ConfigManager(config_path)

            config = manager.load()
            self.assertTrue(config_path.is_file())
            self.assertEqual(config.ai_provider, "gemini")
            self.assertEqual(config.code_prefix, "me")

    def test_save_and_reload_utf8_paths_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "Thư mục cấu hình" / "config.json"
            storage_dir = root / "Kho ảnh meme" / "Tiếng Việt"
            db_path = root / "Cơ sở dữ liệu" / "tool meme.db"

            manager = ConfigManager(config_path)
            saved_config = AppConfig(
                api_key="sk-secret-value-9876",
                ai_provider="openai",
                ai_model="gpt-4o-mini",
                storage_dir=storage_dir,
                db_path=db_path,
                code_prefix="me",
            )
            manager.save(saved_config)

            reloaded = manager.load()
            self.assertEqual(reloaded.api_key, "sk-secret-value-9876")
            self.assertEqual(reloaded.ai_provider, "openai")
            self.assertEqual(reloaded.ai_model, "gpt-4o-mini")
            self.assertEqual(reloaded.storage_dir, storage_dir)
            self.assertEqual(reloaded.db_path, db_path)

    def test_update_and_masked_api_key_never_leaks_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.json"
            manager = ConfigManager(config_path)
            secret = "AIzaSySecretToken1234"

            updated = manager.update(api_key=secret, ai_model="gemini-2.5-flash")
            self.assertEqual(updated.masked_api_key(), "***1234")
            self.assertNotIn(secret, repr(updated))
            self.assertIn("***1234", repr(updated))

            short_cfg = AppConfig(api_key="abc")
            self.assertEqual(short_cfg.masked_api_key(), "***")
            self.assertEqual(AppConfig(api_key="").masked_api_key(), "")

            ai_service = AIService(api_key=secret)
            self.assertTrue(ai_service.is_configured())
            self.assertNotIn(secret, repr(ai_service))


if __name__ == "__main__":
    unittest.main()
