"""Quản lý cấu hình động tại thời điểm chạy và cache registry cho toàn bộ backend."""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from backend.app.core.error_code import ErrorCode
from backend.app.core.exception import AppException

logger = logging.getLogger(__name__)

AppEnv = Literal["dev", "prod", "test"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

DEFAULT_ALLOWED_IMAGE_EXTENSIONS: tuple[str, ...] = (
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
    ".bmp",
)
DEFAULT_EMBEDDING_PROVIDER = "google_genai"
DEFAULT_EMBEDDING_MODEL = "models/gemini-embedding-001"


def get_project_root() -> Path:
    """Trả về thư mục gốc của dự án ToolMeme."""
    return Path(__file__).resolve().parents[3]


def get_default_data_dir() -> Path:
    """Trả về thư mục dữ liệu mặc định (%APPDATA%\\ImgSearch trên Windows)."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            return Path(appdata) / "ImgSearch"
    return Path.home() / ".imgsearch"


def get_default_config_file() -> Path:
    """Trả về đường dẫn tệp cấu hình người dùng từ IMGSEARCH_CONFIG_FILE hoặc mặc định."""
    configured = os.environ.get("IMGSEARCH_CONFIG_FILE", "").strip()
    if configured:
        return Path(configured).expanduser()
    return get_default_data_dir() / "config.env"


def _resolve_project_env_file() -> Path | None:
    """Xác định đường dẫn tệp .env ở gốc dự án; cho phép tắt bằng IMGSEARCH_ENV_FILE=''."""
    raw = os.environ.get("IMGSEARCH_ENV_FILE")
    if raw is None:
        return get_project_root() / ".env"
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() == "none":
        return None
    return Path(cleaned).expanduser()


def mask_secret_value(secret: SecretStr | str | None) -> str:
    """Che dấu chuỗi bí mật để hiển thị an toàn trên UI Settings hoặc log."""
    raw = secret.get_secret_value() if isinstance(secret, SecretStr) else (secret or "")
    cleaned = raw.strip()
    if not cleaned:
        return ""
    if len(cleaned) < 8:
        return "***"
    return f"{cleaned[:3]}...{cleaned[-4:]}"


class Settings(BaseSettings):
    """Cấu hình trung tâm của ứng dụng, hỗ trợ reload động và cô lập môi trường test."""

    model_config = SettingsConfigDict(
        env_prefix="IMGSEARCH_",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "ToolMeme"
    env: AppEnv = "dev"
    log_level: LogLevel | None = None
    sync_worker_mode: bool = False
    auto_create_dirs: bool = True

    api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("IMGSEARCH_API_KEY", "GOOGLE_API_KEY", "api_key"),
    )

    config_file: Path = Field(default_factory=get_default_config_file)
    data_dir: Path = Field(default_factory=get_default_data_dir)
    image_dir: Path | None = None
    thumbnail_dir: Path | None = None
    vector_db_dir: Path | None = None
    sqlite_db_path: Path | None = None
    log_dir: Path | None = None

    embedding_provider: str = DEFAULT_EMBEDDING_PROVIDER
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dimensions: int | None = Field(default=None, ge=1)

    search_top_k: int = Field(default=20, ge=1, le=200)
    search_score_threshold: float = Field(default=0.0, ge=0.0, le=1.0)

    max_image_size_mb: int = Field(default=20, ge=1, le=200)
    allowed_image_extensions: Annotated[tuple[str, ...], NoDecode] = Field(
        default=DEFAULT_ALLOWED_IMAGE_EXTENSIONS
    )
    thumbnail_size: int = Field(default=320, ge=64, le=1024)
    worker_max_threads: int = Field(default=4, ge=1, le=32)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Thứ tự ưu tiên: init > OS env > config.env > .env dự án > file secret."""
        del dotenv_settings  # Thay bằng hai nguồn .env có thứ tự tường minh bên dưới.
        sources: list[PydanticBaseSettingsSource] = [
            init_settings,
            env_settings,
            DotEnvSettingsSource(
                settings_cls,
                env_file=get_default_config_file(),
                env_file_encoding="utf-8",
            ),
        ]
        project_env = _resolve_project_env_file()
        if project_env is not None:
            sources.append(
                DotEnvSettingsSource(
                    settings_cls,
                    env_file=project_env,
                    env_file_encoding="utf-8",
                )
            )
        sources.append(file_secret_settings)
        return tuple(sources)

    @field_validator("api_key", mode="before")
    @classmethod
    def _normalize_api_key(cls, value: Any) -> SecretStr | None:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            cleaned = value.get_secret_value().strip()
            return SecretStr(cleaned) if cleaned else None
        if isinstance(value, str):
            cleaned = value.strip()
            return SecretStr(cleaned) if cleaned else None
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip().upper()
            return cleaned or None
        return value

    @field_validator("env", mode="before")
    @classmethod
    def _normalize_env(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("allowed_image_extensions", mode="before")
    @classmethod
    def _normalize_extensions(cls, value: Any) -> tuple[str, ...]:
        raw_items: Iterable[Any]
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError(
                        "allowed_image_extensions phải là danh sách chuỗi."
                    )
                raw_items = parsed
            else:
                raw_items = stripped.split(",")
        elif isinstance(value, Iterable):
            raw_items = value
        else:
            raise ValueError("allowed_image_extensions phải là chuỗi hoặc iterable.")

        normalized: list[str] = []
        seen: set[str] = set()
        for item in raw_items:
            ext = str(item).strip().lstrip(".").lower()
            if not ext:
                continue
            dotted = f".{ext}"
            if dotted not in seen:
                seen.add(dotted)
                normalized.append(dotted)

        if not normalized:
            raise ValueError("allowed_image_extensions không được để trống.")
        return tuple(normalized)

    @model_validator(mode="after")
    def _finalize_paths(self) -> Settings:
        self.config_file = self.config_file.expanduser().resolve()
        self.data_dir = self.data_dir.expanduser().resolve()

        self.image_dir = (
            (self.data_dir / "images").resolve()
            if self.image_dir is None
            else self.image_dir.expanduser().resolve()
        )
        self.thumbnail_dir = (
            (self.data_dir / "thumbnails").resolve()
            if self.thumbnail_dir is None
            else self.thumbnail_dir.expanduser().resolve()
        )
        self.vector_db_dir = (
            (self.data_dir / "vector_db").resolve()
            if self.vector_db_dir is None
            else self.vector_db_dir.expanduser().resolve()
        )
        self.sqlite_db_path = (
            (
                get_project_root() / "storage" / "toolmeme.db"
                if self.env == "dev"
                else self.data_dir / "toolmeme.db"
            ).resolve()
            if self.sqlite_db_path is None
            else self.sqlite_db_path.expanduser().resolve()
        )
        self.log_dir = (
            (self.data_dir / "logs").resolve()
            if self.log_dir is None
            else self.log_dir.expanduser().resolve()
        )

        if self.auto_create_dirs:
            self.ensure_data_dirs()
        return self

    @property
    def effective_log_level(self) -> LogLevel:
        """Trả về mức log hiệu lực dựa trên log_level tường minh hoặc env."""
        if self.log_level is not None:
            return self.log_level
        return "DEBUG" if self.env == "dev" else "INFO"

    @property
    def max_image_size_bytes(self) -> int:
        """Giới hạn dung lượng ảnh tối đa tính theo byte."""
        return self.max_image_size_mb * 1024 * 1024

    @property
    def has_api_key(self) -> bool:
        """Kiểm tra đã cấu hình API key hợp lệ (khác rỗng) hay chưa."""
        return self.api_key is not None and bool(
            self.api_key.get_secret_value().strip()
        )

    def masked_api_key(self) -> str:
        """Trả về API key đã che dấu để hiển thị an toàn."""
        return mask_secret_value(self.api_key)

    def ensure_data_dirs(self) -> None:
        """Tạo các thư mục lưu trữ nội bộ (không tự tạo image_dir do người dùng cấu hình)."""
        for directory in (
            self.data_dir,
            self.thumbnail_dir,
            self.vector_db_dir,
            self.log_dir,
        ):
            if directory is not None:
                directory.mkdir(parents=True, exist_ok=True)
        if self.sqlite_db_path is not None:
            self.sqlite_db_path.parent.mkdir(parents=True, exist_ok=True)

    def validate_runtime_ready(
        self,
        *,
        require_api_key: bool = True,
        require_image_dir: bool = True,
    ) -> None:
        """Kiểm tra các điều kiện vận hành cốt lõi trước khi thực thi tác vụ AI hoặc quét ảnh."""
        if require_api_key and not self.has_api_key:
            raise AppException(ErrorCode.API_KEY_MISSING)
        if require_image_dir and (
            self.image_dir is None
            or not self.image_dir.exists()
            or not self.image_dir.is_dir()
        ):
            raise AppException(ErrorCode.IMAGE_DIR_NOT_FOUND)

    def to_safe_dict(self) -> dict[str, Any]:
        """Xuất cấu hình dạng dict an toàn (che API key, chuyển Path sang str)."""
        data = self.model_dump()
        data["api_key"] = self.masked_api_key()
        for key, value in list(data.items()):
            if isinstance(value, Path):
                data[key] = str(value)
        return data


_CACHE_LOCK = threading.RLock()
_CACHE_CLEARERS: list[Callable[[], None]] = []


def register_cache_clearer(clearer: Callable[[], None]) -> Callable[[], None]:
    """Đăng ký callback xóa cache singleton để gọi lại khi clear_settings_cache()."""
    with _CACHE_LOCK:
        if clearer not in _CACHE_CLEARERS:
            _CACHE_CLEARERS.append(clearer)
    return clearer


def unregister_cache_clearer(clearer: Callable[[], None]) -> None:
    """Gỡ bỏ callback xóa cache đã đăng ký nếu tồn tại."""
    with _CACHE_LOCK:
        if clearer in _CACHE_CLEARERS:
            _CACHE_CLEARERS.remove(clearer)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Trả về singleton Settings được cache trong bộ nhớ."""
    return Settings()


def clear_settings_cache() -> None:
    """Xóa cache Settings và toàn bộ provider phụ thuộc theo thứ tự LIFO."""
    with _CACHE_LOCK:
        get_settings.cache_clear()
        clearers = list(reversed(_CACHE_CLEARERS))

    for clearer in clearers:
        try:
            clearer()
        except Exception:
            logger.warning("Failed to run cache clearer %r", clearer, exc_info=True)
