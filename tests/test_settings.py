"""Kiểm thử đơn vị cho lớp EnvSettings quản lý cấu hình từ file .env."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src.app.config import (
    EnvSettings,
    Settings,
    SettingsError,
    SettingsFileNotFoundError,
    SettingsValidationError,
    get_base_dir,
    get_default_env_path,
    get_settings,
    mask_secret,
    mask_uri_credentials,
)

_TEST_ENV_KEYS = (
    "MONGODB_USERNAME",
    "MONGODB_PASSWORD",
    "MONGODB_URI",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "APP_ENV",
    "MAX_WORKERS",
    "TIMEOUT_SEC",
    "DEBUG_MODE",
    "MEME_DIR",
    "DEFAULT_TAGS",
    "EMPTY_KEY",
    "CUSTOM_SECRET",
    "AUTH_TOKEN",
    "SECRET_URL",
    "EXTRA_KEY",
    "OS_ONLY_KEY",
    "VIETNAMESE_TITLE",
)


class TestEnvSettings(unittest.TestCase):
    """Kiểm thử toàn diện đọc, ép kiểu, reload, đa luồng và bảo mật cho EnvSettings."""

    def setUp(self) -> None:
        EnvSettings.reset_instance()
        self._env_patcher = patch.dict(os.environ, {}, clear=False)
        self._env_patcher.start()
        for key in _TEST_ENV_KEYS:
            os.environ.pop(key, None)

    def tearDown(self) -> None:
        EnvSettings.reset_instance()
        self._env_patcher.stop()

    def test_base_dir_and_default_env_path(self) -> None:
        base_dir = get_base_dir()
        self.assertTrue((base_dir / "AGENTS.md").is_file())
        self.assertTrue((base_dir / "main.py").is_file())
        self.assertEqual(get_default_env_path(), base_dir / ".env")
        self.assertEqual(get_default_env_path(Path("D:/custom")), Path("D:/custom/.env"))

    def test_load_all_env_keys_standard_and_custom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "MONGODB_USERNAME=meme_admin",
                        "MONGODB_PASSWORD=SuperSecretPass123!",
                        "MONGODB_URI=mongodb+srv://meme_admin:SuperSecretPass123!@cluster.example.net/toolmeme",
                        "GOOGLE_API_KEY=AIzaSyTestGoogleKey9999",
                        "APP_ENV=production",
                        "MAX_WORKERS=8",
                        "TIMEOUT_SEC=12.5",
                        "DEBUG_MODE=true",
                        "MEME_DIR=assets/memes",
                        "DEFAULT_TAGS=hài hước, mèo, vui nhộn",
                        "EMPTY_KEY=",
                    ]
                ),
                encoding="utf-8",
            )

            settings = Settings(env_file)
            self.assertIs(Settings, EnvSettings)
            self.assertTrue(settings.is_loaded)
            self.assertTrue(settings.env_file_exists)
            self.assertEqual(settings.env_path, env_file)

            self.assertEqual(settings.mongodb_username, "meme_admin")
            self.assertEqual(settings.mongodb_password, "SuperSecretPass123!")
            self.assertEqual(
                settings.mongodb_uri,
                "mongodb+srv://meme_admin:SuperSecretPass123!@cluster.example.net/toolmeme",
            )
            self.assertEqual(settings.google_api_key, "AIzaSyTestGoogleKey9999")

            expected_keys = (
                "MONGODB_USERNAME",
                "MONGODB_PASSWORD",
                "MONGODB_URI",
                "GOOGLE_API_KEY",
                "APP_ENV",
                "MAX_WORKERS",
                "TIMEOUT_SEC",
                "DEBUG_MODE",
                "MEME_DIR",
                "DEFAULT_TAGS",
                "EMPTY_KEY",
            )
            self.assertEqual(settings.keys(), expected_keys)
            self.assertEqual(tuple(settings), expected_keys)
            self.assertEqual(len(settings), len(expected_keys))
            self.assertIn("APP_ENV", settings)
            self.assertIn("EMPTY_KEY", settings)
            self.assertNotIn("UNKNOWN_KEY", settings)
            self.assertEqual(settings["APP_ENV"], "production")
            self.assertEqual(settings["EMPTY_KEY"], "")
            self.assertEqual(settings.as_dict()["MAX_WORKERS"], "8")

            with self.assertRaises(KeyError):
                _ = settings["UNKNOWN_KEY"]

    def test_utf8_bom_and_vietnamese_paths_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_dir = Path(tmp) / "Thư mục cấu hình" / "tệp môi trường"
            env_dir.mkdir(parents=True, exist_ok=True)
            env_file = env_dir / ".env"
            env_file.write_text(
                "MONGODB_USERNAME=quản_trị_viên\n"
                "VIETNAMESE_TITLE=Kho ảnh meme tiếng Việt\n"
                "MEME_DIR=Kho ảnh/Tiếng Việt\n",
                encoding="utf-8-sig",
            )

            settings = EnvSettings(env_file)
            self.assertTrue(settings.is_loaded)
            self.assertEqual(settings.keys()[0], "MONGODB_USERNAME")
            self.assertNotIn("\ufeffMONGODB_USERNAME", settings)
            self.assertEqual(settings.mongodb_username, "quản_trị_viên")
            self.assertEqual(settings.get("VIETNAMESE_TITLE"), "Kho ảnh meme tiếng Việt")
            self.assertEqual(
                settings.get_path("MEME_DIR"),
                get_base_dir() / Path("Kho ảnh/Tiếng Việt"),
            )

    def test_typed_getters_and_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            abs_dir = Path(tmp) / "kho ảnh tuyệt đối"
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "MAX_WORKERS=16",
                        "TIMEOUT_SEC=3.25",
                        "DEBUG_MODE=YES",
                        "FEATURE_OFF=0",
                        "INVALID_INT=abc",
                        "INVALID_FLOAT=xyz",
                        "INVALID_BOOL=maybe",
                        "REL_DIR=data/memes",
                        f"ABS_DIR={abs_dir}",
                        "DEFAULT_TAGS=mèo, chó , , vịt",
                        "EMPTY_KEY=   ",
                    ]
                ),
                encoding="utf-8",
            )

            settings = EnvSettings(env_file)

            self.assertEqual(settings.get_int("MAX_WORKERS"), 16)
            self.assertEqual(settings.get_int("MISSING_INT", 4), 4)
            self.assertEqual(settings.get_int("EMPTY_KEY", 9), 9)
            self.assertEqual(settings.get_float("TIMEOUT_SEC"), 3.25)
            self.assertEqual(settings.get_float("MISSING_FLOAT", 1.5), 1.5)
            self.assertTrue(settings.get_bool("DEBUG_MODE"))
            self.assertFalse(settings.get_bool("FEATURE_OFF", default=True))
            self.assertTrue(settings.get_bool("MISSING_BOOL", default=True))

            self.assertEqual(settings.get_path("REL_DIR"), get_base_dir() / "data" / "memes")
            self.assertEqual(settings.get_path("REL_DIR", resolve_relative=False), Path("data/memes"))
            self.assertEqual(settings.get_path("ABS_DIR"), abs_dir)
            self.assertEqual(settings.get_path("MISSING_PATH", Path("fallback")), Path("fallback"))

            self.assertEqual(settings.get_list("DEFAULT_TAGS"), ["mèo", "chó", "vịt"])
            self.assertEqual(settings.get_list("MISSING_LIST", ("a", "b")), ["a", "b"])
            self.assertEqual(settings.get_required("MAX_WORKERS"), "16")

            self.assertEqual(
                settings.missing_keys(["MAX_WORKERS", "EMPTY_KEY", "MISSING_KEY"]),
                ["EMPTY_KEY", "MISSING_KEY"],
            )
            settings.validate_required(["MAX_WORKERS", "TIMEOUT_SEC"])

            with self.assertRaises(SettingsValidationError):
                settings.get_int("INVALID_INT")
            with self.assertRaises(SettingsValidationError):
                settings.get_float("INVALID_FLOAT")
            with self.assertRaises(SettingsValidationError):
                settings.get_bool("INVALID_BOOL")
            with self.assertRaises(SettingsValidationError):
                settings.get_required("EMPTY_KEY")
            with self.assertRaises(SettingsValidationError):
                settings.get_required("MISSING_KEY")
            with self.assertRaises(SettingsValidationError):
                settings.validate_required(["MAX_WORKERS", "MISSING_KEY"])

    def test_google_api_key_falls_back_to_gemini_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "GOOGLE_API_KEY=\nGEMINI_API_KEY=gemini-fallback-key-7777\n",
                encoding="utf-8",
            )
            settings = EnvSettings(env_file)
            self.assertEqual(settings.google_api_key, "gemini-fallback-key-7777")

    def test_os_environ_precedence_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "GOOGLE_API_KEY=from-dotenv-key\nEXTRA_KEY=from-dotenv-extra\n",
                encoding="utf-8",
            )
            os.environ["GOOGLE_API_KEY"] = "from-os-environ-key"
            os.environ["OS_ONLY_KEY"] = "os-only-value"

            default_settings = EnvSettings(env_file)
            self.assertEqual(default_settings.google_api_key, "from-os-environ-key")
            self.assertEqual(default_settings.get("EXTRA_KEY"), "from-dotenv-extra")
            self.assertEqual(default_settings.get("OS_ONLY_KEY"), "os-only-value")
            self.assertNotIn("EXTRA_KEY", os.environ)

            default_settings.apply_to_environ(override=False)
            self.assertEqual(os.environ["EXTRA_KEY"], "from-dotenv-extra")
            self.assertEqual(os.environ["GOOGLE_API_KEY"], "from-os-environ-key")

            override_settings = EnvSettings(
                env_file,
                override_environ=True,
                export_to_environ=True,
            )
            self.assertEqual(override_settings.google_api_key, "from-dotenv-key")
            self.assertEqual(os.environ["GOOGLE_API_KEY"], "from-dotenv-key")

            isolated_settings = EnvSettings(env_file, use_os_environ=False)
            self.assertEqual(isolated_settings.google_api_key, "from-dotenv-key")
            self.assertIsNone(isolated_settings.get("OS_ONLY_KEY"))
            self.assertNotIn("OS_ONLY_KEY", isolated_settings)

    def test_reload_updates_adds_and_removes_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "APP_ENV=development\nOLD_KEY=legacy\nMAX_WORKERS=2\n",
                encoding="utf-8",
            )
            settings = EnvSettings(env_file)
            self.assertEqual(settings.get("APP_ENV"), "development")
            self.assertIn("OLD_KEY", settings)
            self.assertEqual(settings.get_int("MAX_WORKERS"), 2)

            env_file.write_text(
                "APP_ENV=staging\nMAX_WORKERS=12\nEXTRA_KEY=new-value\n",
                encoding="utf-8",
            )
            reloaded = settings.reload()
            self.assertEqual(reloaded["APP_ENV"], "staging")
            self.assertEqual(settings.get_int("MAX_WORKERS"), 12)
            self.assertEqual(settings.get("EXTRA_KEY"), "new-value")
            self.assertNotIn("OLD_KEY", settings)

            with self.assertRaises(SettingsError):
                EnvSettings("")
            with self.assertRaises(SettingsError):
                EnvSettings(Path(tmp))

    def test_missing_env_file_strict_vs_non_strict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_file = Path(tmp) / "does_not_exist.env"
            os.environ["OS_ONLY_KEY"] = "available-from-os"

            with self.assertLogs("src.app.config.settings", level="WARNING") as cm:
                settings = EnvSettings(missing_file, strict=False)
            self.assertTrue(
                any("Không tìm thấy file cấu hình .env" in msg for msg in cm.output)
            )
            self.assertFalse(settings.is_loaded)
            self.assertFalse(settings.env_file_exists)
            self.assertEqual(settings.as_dict(), {})
            self.assertEqual(settings.get("OS_ONLY_KEY"), "available-from-os")

            with self.assertRaises(SettingsFileNotFoundError):
                EnvSettings(missing_file, strict=True)

    def test_secret_masking_and_safe_diagnostics(self) -> None:
        self.assertEqual(mask_secret(None), "")
        self.assertEqual(mask_secret(""), "")
        self.assertEqual(mask_secret("abc"), "***")
        self.assertEqual(mask_secret("Secret1234"), "***1234")

        self.assertEqual(
            mask_uri_credentials(
                "mongodb+srv://tooluser:p@ss:word@cluster0.mongodb.net/meme_db?retryWrites=true"
            ),
            "mongodb+srv://tooluser:***@cluster0.mongodb.net/meme_db?retryWrites=true",
        )
        self.assertEqual(
            mask_uri_credentials("mongodb://localhost:27017/meme_db"),
            "mongodb://localhost:27017/meme_db",
        )
        self.assertEqual(mask_uri_credentials("not-a-uri-secret"), "***cret")

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            api_key = "AIzaSyVerySecretToken5678"
            db_pass = "MyUltraSecretPass!"
            custom_secret = "CustomTopSecret9999"
            auth_token = "BearerPrivateToken4321"
            secret_url = "https://internal.service.local/private-endpoint"

            env_file.write_text(
                "\n".join(
                    [
                        "MONGODB_USERNAME=meme_user",
                        f"MONGODB_PASSWORD={db_pass}",
                        f"MONGODB_URI=mongodb+srv://meme_user:{db_pass}@cluster0.example.com/toolmeme",
                        f"GOOGLE_API_KEY={api_key}",
                        f"CUSTOM_SECRET={custom_secret}",
                        f"AUTH_TOKEN={auth_token}",
                        f"SECRET_URL={secret_url}",
                        "APP_ENV=production",
                    ]
                ),
                encoding="utf-8",
            )

            settings = EnvSettings(env_file)
            safe_dict = settings.to_safe_dict()
            text_repr = repr(settings)

            self.assertEqual(safe_dict["MONGODB_USERNAME"], "meme_user")
            self.assertEqual(safe_dict["APP_ENV"], "production")
            self.assertEqual(safe_dict["MONGODB_PASSWORD"], "***ass!")
            self.assertEqual(
                safe_dict["MONGODB_URI"],
                "mongodb+srv://meme_user:***@cluster0.example.com/toolmeme",
            )
            self.assertEqual(safe_dict["GOOGLE_API_KEY"], "***5678")
            self.assertEqual(safe_dict["CUSTOM_SECRET"], "***9999")
            self.assertEqual(safe_dict["AUTH_TOKEN"], "***4321")
            self.assertEqual(safe_dict["SECRET_URL"], "***oint")

            for secret in (api_key, db_pass, custom_secret, auth_token, secret_url):
                self.assertNotIn(secret, str(safe_dict))
                self.assertNotIn(secret, text_repr)

    def test_singleton_and_thread_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_one = Path(tmp) / "one.env"
            env_two = Path(tmp) / "two.env"
            env_one.write_text("APP_ENV=one\nMAX_WORKERS=4\n", encoding="utf-8")
            env_two.write_text("APP_ENV=two\nMAX_WORKERS=8\n", encoding="utf-8")

            s1 = get_settings(env_one)
            s2 = EnvSettings.get_instance()
            self.assertIs(s1, s2)
            self.assertEqual(s2.get("APP_ENV"), "one")

            s3 = get_settings(env_two)
            self.assertIs(s1, s3)
            self.assertEqual(s3.get("APP_ENV"), "two")
            self.assertEqual(s3.get_int("MAX_WORKERS"), 8)

            errors: list[Exception] = []

            def worker(idx: int) -> None:
                try:
                    for step in range(25):
                        if step % 10 == 0 and idx == 0:
                            s3.reload()
                        _ = s3.get("APP_ENV")
                        _ = s3.get_int("MAX_WORKERS")
                        _ = s3.to_safe_dict()
                        _ = repr(s3)
                except Exception as exc:  # pragma: no cover - fail test on error
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
