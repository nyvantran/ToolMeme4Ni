"""Unit tests cho backend.app.core.config."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.core.config import (
    Settings,
    clear_settings_cache,
    get_project_root,
    get_settings,
    register_cache_clearer,
    unregister_cache_clearer,
)
from backend.app.core.error_code import ErrorCode
from backend.app.core.exception import AppException


def test_settings_source_precedence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    project_env = tmp_path / "project.env"
    project_env.write_text(
        "IMGSEARCH_SEARCH_TOP_K=10\nIMGSEARCH_APP_NAME=FromProjectEnv\nGOOGLE_API_KEY=AIzaProjectKey123456\n",
        encoding="utf-8",
    )
    user_config = tmp_path / "config.env"
    user_config.write_text(
        "IMGSEARCH_SEARCH_TOP_K=30\nIMGSEARCH_API_KEY=sk-ConfigEnvKey9999\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("IMGSEARCH_ENV_FILE", str(project_env))
    monkeypatch.setenv("IMGSEARCH_CONFIG_FILE", str(user_config))
    monkeypatch.setenv("IMGSEARCH_SEARCH_TOP_K", "40")

    cfg_from_env = Settings()
    assert cfg_from_env.app_name == "FromProjectEnv"
    assert cfg_from_env.search_top_k == 40
    assert cfg_from_env.api_key is not None
    assert cfg_from_env.api_key.get_secret_value() == "sk-ConfigEnvKey9999"

    cfg_from_init = Settings(search_top_k=55, api_key="sk-InitOverride1234")
    assert cfg_from_init.search_top_k == 55
    assert cfg_from_init.api_key is not None
    assert cfg_from_init.api_key.get_secret_value() == "sk-InitOverride1234"


def test_google_api_key_fallback_and_imgsearch_priority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "AIzaFallbackKey12345")
    cfg_fallback = Settings()
    assert cfg_fallback.has_api_key is True
    assert cfg_fallback.api_key is not None
    assert cfg_fallback.api_key.get_secret_value() == "AIzaFallbackKey12345"

    monkeypatch.setenv("IMGSEARCH_API_KEY", "sk-PrimaryKey567890")
    cfg_primary = Settings()
    assert cfg_primary.api_key is not None
    assert cfg_primary.api_key.get_secret_value() == "sk-PrimaryKey567890"


def test_secret_masking_and_blank_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IMGSEARCH_API_KEY", "   ")
    blank_cfg = Settings()
    assert blank_cfg.api_key is None
    assert blank_cfg.has_api_key is False
    assert blank_cfg.masked_api_key() == ""

    short_cfg = Settings(api_key="abc12")
    assert short_cfg.masked_api_key() == "***"

    secret_val = "sk-super-secret-value-9876"
    cfg = Settings(api_key=secret_val)
    assert cfg.masked_api_key() == "sk-...9876"
    safe = cfg.to_safe_dict()
    assert safe["api_key"] == "sk-...9876"
    assert isinstance(safe["data_dir"], str)
    assert secret_val not in repr(cfg)


def test_paths_creation_and_runtime_readiness(tmp_path: Path) -> None:
    missing_image_dir = tmp_path / "nonexistent_images"
    cfg = Settings(image_dir=missing_image_dir)

    assert cfg.data_dir.exists()
    assert cfg.thumbnail_dir is not None and cfg.thumbnail_dir.exists()
    assert cfg.vector_db_dir is not None and cfg.vector_db_dir.exists()
    assert cfg.log_dir is not None and cfg.log_dir.exists()
    assert cfg.sqlite_db_path is not None and cfg.sqlite_db_path.parent.exists()
    # Tuyệt đối không tự tạo image_dir nếu người dùng trỏ tới thư mục không tồn tại
    assert not missing_image_dir.exists()

    with pytest.raises(AppException) as missing_key_exc:
        cfg.validate_runtime_ready()
    assert missing_key_exc.value.error_code == ErrorCode.API_KEY_MISSING

    cfg_with_key = Settings(api_key="sk-valid-key-1234", image_dir=missing_image_dir)
    with pytest.raises(AppException) as missing_dir_exc:
        cfg_with_key.validate_runtime_ready()
    assert missing_dir_exc.value.error_code == ErrorCode.IMAGE_DIR_NOT_FOUND

    missing_image_dir.mkdir()
    cfg_with_key.validate_runtime_ready()


def test_allowed_image_extensions_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg_list = Settings(allowed_image_extensions=["JPG", ".png", "..WebP", "jpg", " "])
    assert cfg_list.allowed_image_extensions == (".jpg", ".png", ".webp")

    monkeypatch.setenv("IMGSEARCH_ALLOWED_IMAGE_EXTENSIONS", "GIF, .bmp , ..JPEG")
    cfg_csv = Settings()
    assert cfg_csv.allowed_image_extensions == (".gif", ".bmp", ".jpeg")

    monkeypatch.setenv("IMGSEARCH_ALLOWED_IMAGE_EXTENSIONS", '["PNG", ".webp"]')
    cfg_json = Settings()
    assert cfg_json.allowed_image_extensions == (".png", ".webp")

    with pytest.raises(ValidationError):
        Settings(allowed_image_extensions=["", "..."])


def test_singleton_and_cache_clearer_registry_lifo_and_resilience(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = get_settings()
    second = get_settings()
    assert first is second

    call_order: list[str] = []

    def clearer_one() -> None:
        call_order.append("one")

    def failing_clearer() -> None:
        call_order.append("failing")
        raise RuntimeError("boom")

    def clearer_two() -> None:
        call_order.append("two")

    register_cache_clearer(clearer_one)
    register_cache_clearer(failing_clearer)
    register_cache_clearer(clearer_two)
    try:
        monkeypatch.setenv("IMGSEARCH_APP_NAME", "ReloadedToolMeme")
        clear_settings_cache()

        assert call_order == ["two", "failing", "one"]
        reloaded = get_settings()
        assert reloaded is not first
        assert reloaded.app_name == "ReloadedToolMeme"
    finally:
        unregister_cache_clearer(clearer_one)
        unregister_cache_clearer(failing_clearer)
        unregister_cache_clearer(clearer_two)


def test_sqlite_db_path_defaults_by_env_and_override(tmp_path: Path) -> None:
    dev_cfg = Settings(env="dev", auto_create_dirs=False)
    assert (
        dev_cfg.sqlite_db_path
        == (get_project_root() / "storage" / "toolmeme.db").resolve()
    )

    prod_data = tmp_path / "appdata"
    prod_cfg = Settings(env="prod", data_dir=prod_data, auto_create_dirs=False)
    assert prod_cfg.sqlite_db_path == (prod_data / "toolmeme.db").resolve()

    test_data = tmp_path / "testdata"
    test_cfg = Settings(env="test", data_dir=test_data, auto_create_dirs=False)
    assert test_cfg.sqlite_db_path == (test_data / "toolmeme.db").resolve()

    custom_db = tmp_path / "custom" / "override.db"
    override_dev = Settings(env="dev", sqlite_db_path=custom_db, auto_create_dirs=False)
    override_prod = Settings(
        env="prod", sqlite_db_path=custom_db, auto_create_dirs=False
    )
    assert override_dev.sqlite_db_path == custom_db.resolve()
    assert override_prod.sqlite_db_path == custom_db.resolve()
