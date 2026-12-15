"""Quản lý đọc, ép kiểu, reload và bảo vệ toàn bộ biến cấu hình từ file .env."""

from __future__ import annotations

import logging
import os
import re
import threading
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import ClassVar

from dotenv import dotenv_values

logger = logging.getLogger(__name__)

_TRUE_VALUES: frozenset[str] = frozenset({"1", "true", "t", "yes", "y", "on"})
_FALSE_VALUES: frozenset[str] = frozenset({"0", "false", "f", "no", "n", "off"})

_SENSITIVE_TOKENS: frozenset[str] = frozenset(
    {
        "KEY",
        "APIKEY",
        "SECRET",
        "PASSWORD",
        "PASSWD",
        "PASS",
        "PWD",
        "TOKEN",
        "CREDENTIAL",
        "CREDENTIALS",
        "AUTH",
        "PRIVATE",
    }
)
_SENSITIVE_SUFFIXES: tuple[str, ...] = (
    "KEY",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "TOKEN",
)
_URI_TOKENS: frozenset[str] = frozenset({"URI", "URL", "DSN"})
_KEY_SPLIT_PATTERN: re.Pattern[str] = re.compile(r"[^A-Z0-9]+")


class SettingsError(Exception):
    """Ngoại lệ gốc cho các lỗi liên quan đến cấu hình .env."""


class SettingsFileNotFoundError(SettingsError):
    """Ném ra khi không tìm thấy file .env ở chế độ nghiêm ngặt (strict=True)."""


class SettingsValidationError(SettingsError):
    """Ném ra khi thiếu biến cấu hình bắt buộc hoặc sai định dạng ép kiểu."""


def get_base_dir() -> Path:
    """Trả về thư mục gốc của dự án ToolMeme bất kể Working Directory hiện tại."""
    return Path(__file__).resolve().parents[3]


def get_default_env_path(base_dir: Path | str | None = None) -> Path:
    """Trả về đường dẫn mặc định tới file .env ở thư mục gốc dự án."""
    root = Path(base_dir) if base_dir is not None else get_base_dir()
    return root / ".env"


def mask_secret(value: str | None) -> str:
    """Che chuỗi bí mật khi hiển thị trong log, repr hoặc thông điệp chẩn đoán."""
    if not value:
        return ""
    if len(value) < 4:
        return "***"
    return f"***{value[-4:]}"


def mask_uri_credentials(uri: str | None) -> str:
    """Che mật khẩu trong chuỗi kết nối URI dạng scheme://user:password@host/db."""
    if not uri:
        return ""
    scheme_sep = uri.find("://")
    if scheme_sep < 0:
        return mask_secret(uri)

    scheme = uri[:scheme_sep]
    remainder = uri[scheme_sep + 3 :]

    split_positions = [pos for marker in ("/", "?", "#") if (pos := remainder.find(marker)) >= 0]
    if split_positions:
        boundary = min(split_positions)
        authority = remainder[:boundary]
        rest = remainder[boundary:]
    else:
        authority = remainder
        rest = ""

    if "@" not in authority:
        return uri

    userinfo, hostport = authority.rsplit("@", 1)
    if ":" in userinfo:
        username, _ = userinfo.split(":", 1)
        masked_userinfo = f"{username}:***" if username else "***"
    else:
        masked_userinfo = "***"
    return f"{scheme}://{masked_userinfo}@{hostport}{rest}"


def _tokenize_key(key: str) -> list[str]:
    """Tách tên biến môi trường thành các token chữ hoa để nhận diện độ nhạy cảm."""
    return [token for token in _KEY_SPLIT_PATTERN.split(key.strip().upper()) if token]


def is_sensitive_key(key: str) -> bool:
    """Kiểm tra xem tên biến cấu hình có khả năng chứa thông tin nhạy cảm hay không."""
    upper_key = key.strip().upper()
    if not upper_key:
        return False
    tokens = _tokenize_key(upper_key)
    if any(token in _SENSITIVE_TOKENS for token in tokens):
        return True
    return upper_key.endswith(_SENSITIVE_SUFFIXES)


def is_uri_key(key: str) -> bool:
    """Kiểm tra xem tên biến cấu hình có đại diện cho chuỗi URI/URL/DSN hay không."""
    upper_key = key.strip().upper()
    if not upper_key:
        return False
    tokens = _tokenize_key(upper_key)
    return any(token in _URI_TOKENS for token in tokens) or "CONNECTION_STRING" in upper_key


def mask_value(key: str, value: str) -> str:
    """Che giấu giá trị cấu hình nếu key mang thông tin nhạy cảm hoặc URI có credentials."""
    if not value:
        return ""
    if is_uri_key(key):
        masked_uri = mask_uri_credentials(value)
        if masked_uri != value:
            return masked_uri
        if is_sensitive_key(key):
            return mask_secret(value)
        return masked_uri
    if is_sensitive_key(key):
        return mask_secret(value)
    return value


def _normalize_env_path(env_path: Path | str | None) -> Path:
    """Chuẩn hóa đường dẫn tới file .env bằng pathlib.Path."""
    if env_path is None:
        return get_default_env_path()
    if isinstance(env_path, str):
        stripped = env_path.strip()
        if not stripped:
            raise SettingsError("Đường dẫn file .env không được để trống.")
        return Path(stripped)
    return env_path


class EnvSettings:
    """Lớp quản lý đọc, ép kiểu, reload và bảo vệ toàn bộ biến cấu hình từ file .env."""

    _instance: ClassVar[EnvSettings | None] = None
    _instance_lock: ClassVar[threading.RLock] = threading.RLock()

    def __init__(
        self,
        env_path: Path | str | None = None,
        *,
        use_os_environ: bool = True,
        override_environ: bool = False,
        export_to_environ: bool = False,
        strict: bool = False,
        encoding: str = "utf-8-sig",
    ) -> None:
        self._lock = threading.RLock()
        self._env_path: Path = _normalize_env_path(env_path)
        self._use_os_environ: bool = use_os_environ
        self._override_environ: bool = override_environ
        self._export_to_environ: bool = export_to_environ
        self._strict: bool = strict
        self._encoding: str = encoding
        self._file_values: dict[str, str] = {}
        self._values: dict[str, str] = {}
        self._is_loaded: bool = False
        self.load()

    @classmethod
    def get_instance(
        cls,
        env_path: Path | str | None = None,
        *,
        use_os_environ: bool = True,
        override_environ: bool = False,
        export_to_environ: bool = False,
        strict: bool = False,
        encoding: str = "utf-8-sig",
        reload: bool = False,
    ) -> EnvSettings:
        """Trả về instance Singleton dùng chung của EnvSettings."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls(
                    env_path=env_path,
                    use_os_environ=use_os_environ,
                    override_environ=override_environ,
                    export_to_environ=export_to_environ,
                    strict=strict,
                    encoding=encoding,
                )
            elif reload or (
                env_path is not None and _normalize_env_path(env_path) != cls._instance.env_path
            ):
                cls._instance.reload(
                    env_path=env_path,
                    use_os_environ=use_os_environ,
                    override_environ=override_environ,
                    export_to_environ=export_to_environ,
                    strict=strict,
                    encoding=encoding,
                )
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Đặt lại instance Singleton (phục vụ kiểm thử hoặc khởi tạo lại)."""
        with cls._instance_lock:
            cls._instance = None

    @property
    def env_path(self) -> Path:
        """Đường dẫn tới file .env đang được quản lý."""
        with self._lock:
            return self._env_path

    @property
    def env_file_exists(self) -> bool:
        """Kiểm tra file .env có tồn tại trên ổ đĩa hay không."""
        with self._lock:
            return self._env_path.is_file()

    @property
    def is_loaded(self) -> bool:
        """Trả về True nếu file .env đã được đọc thành công."""
        with self._lock:
            return self._is_loaded

    @property
    def mongodb_username(self) -> str:
        """Tên đăng nhập MongoDB (MONGODB_USERNAME)."""
        return (self.get("MONGODB_USERNAME") or "").strip()

    @property
    def mongodb_password(self) -> str:
        """Mật khẩu MongoDB (MONGODB_PASSWORD)."""
        return self.get("MONGODB_PASSWORD") or ""

    @property
    def mongodb_uri(self) -> str:
        """Chuỗi kết nối MongoDB (MONGODB_URI)."""
        return (self.get("MONGODB_URI") or "").strip()

    @property
    def google_api_key(self) -> str:
        """API key Google/Gemini (ưu tiên GOOGLE_API_KEY, fallback GEMINI_API_KEY)."""
        return (self.get("GOOGLE_API_KEY") or "").strip() or (
            self.get("GEMINI_API_KEY") or ""
        ).strip()

    def load(self) -> dict[str, str]:
        """Đọc toàn bộ cặp biến cấu hình từ file .env vào bộ nhớ an toàn luồng."""
        with self._lock:
            if not self._env_path.exists():
                if self._strict:
                    raise SettingsFileNotFoundError(
                        f"Không tìm thấy file cấu hình .env tại: {self._env_path}"
                    )
                logger.warning("Không tìm thấy file cấu hình .env tại: %s", self._env_path)
                self._file_values = {}
                self._values = {}
                self._is_loaded = False
                return {}

            if not self._env_path.is_file():
                raise SettingsError(
                    f"Đường dẫn .env không phải là tệp tin hợp lệ: {self._env_path}"
                )

            try:
                raw_values = dotenv_values(self._env_path, encoding=self._encoding)
            except (OSError, UnicodeDecodeError) as exc:
                raise SettingsError(
                    f"Không thể đọc file .env tại '{self._env_path}': {exc}"
                ) from exc

            file_values: dict[str, str] = {}
            for raw_key, raw_val in raw_values.items():
                if raw_key is None:
                    continue
                key = str(raw_key).strip()
                if not key:
                    continue
                file_values[key] = "" if raw_val is None else str(raw_val)

            merged = dict(file_values)
            if self._use_os_environ and not self._override_environ:
                for key in merged:
                    if key in os.environ:
                        merged[key] = os.environ[key]

            self._file_values = file_values
            self._values = merged
            self._is_loaded = True

            if self._export_to_environ:
                self.apply_to_environ(override=self._override_environ)

            return dict(self._values)

    def reload(
        self,
        *,
        env_path: Path | str | None = None,
        use_os_environ: bool | None = None,
        override_environ: bool | None = None,
        export_to_environ: bool | None = None,
        strict: bool | None = None,
        encoding: str | None = None,
    ) -> dict[str, str]:
        """Nạp lại toàn bộ biến cấu hình từ file .env và cập nhật tùy chọn khi cần."""
        with self._lock:
            if env_path is not None:
                self._env_path = _normalize_env_path(env_path)
            if use_os_environ is not None:
                self._use_os_environ = use_os_environ
            if override_environ is not None:
                self._override_environ = override_environ
            if export_to_environ is not None:
                self._export_to_environ = export_to_environ
            if strict is not None:
                self._strict = strict
            if encoding is not None:
                self._encoding = encoding
            return self.load()

    def apply_to_environ(self, *, override: bool = False) -> None:
        """Đồng bộ các biến đã đọc từ file .env vào os.environ cho các SDK ngoài."""
        with self._lock:
            for key, value in self._file_values.items():
                if override or key not in os.environ:
                    os.environ[key] = value

    def keys(self) -> tuple[str, ...]:
        """Trả về toàn bộ tên biến cấu hình đã đọc từ file .env."""
        with self._lock:
            return tuple(self._values.keys())

    def as_dict(self) -> dict[str, str]:
        """Trả về bản sao toàn bộ biến cấu hình trong .env (tránh in trực tiếp ra log)."""
        with self._lock:
            return dict(self._values)

    def to_safe_dict(self) -> dict[str, str]:
        """Trả về bản sao toàn bộ biến cấu hình đã che giấu bí mật và mật khẩu URI."""
        with self._lock:
            return {key: mask_value(key, value) for key, value in self._values.items()}

    def get(self, key: str, default: str | None = None) -> str | None:
        """Lấy giá trị chuỗi của biến cấu hình, hỗ trợ fallback sang os.environ."""
        with self._lock:
            if key in self._values:
                return self._values[key]
            if self._use_os_environ and key in os.environ:
                return os.environ[key]
            return default

    def get_required(self, key: str) -> str:
        """Lấy biến cấu hình bắt buộc; ném SettingsValidationError nếu thiếu hoặc rỗng."""
        value = self.get(key)
        if value is None or not value.strip():
            raise SettingsValidationError(
                f"Biến cấu hình bắt buộc '{key}' chưa được thiết lập hoặc đang để trống."
            )
        return value

    def get_int(self, key: str, default: int | None = None) -> int | None:
        """Đọc và ép kiểu biến cấu hình sang số nguyên int."""
        raw = self.get(key)
        if raw is None or not raw.strip():
            return default
        try:
            return int(raw.strip())
        except ValueError as exc:
            raise SettingsValidationError(
                f"Biến cấu hình '{key}' phải là số nguyên hợp lệ."
            ) from exc

    def get_float(self, key: str, default: float | None = None) -> float | None:
        """Đọc và ép kiểu biến cấu hình sang số thực float."""
        raw = self.get(key)
        if raw is None or not raw.strip():
            return default
        try:
            return float(raw.strip())
        except ValueError as exc:
            raise SettingsValidationError(
                f"Biến cấu hình '{key}' phải là số thực hợp lệ."
            ) from exc

    def get_bool(self, key: str, default: bool = False) -> bool:
        """Đọc và ép kiểu biến cấu hình sang giá trị boolean."""
        raw = self.get(key)
        if raw is None or not raw.strip():
            return default
        normalized = raw.strip().lower()
        if normalized in _TRUE_VALUES:
            return True
        if normalized in _FALSE_VALUES:
            return False
        raise SettingsValidationError(
            f"Biến cấu hình '{key}' phải là giá trị boolean hợp lệ (true/false/1/0/yes/no/on/off)."
        )

    def get_path(
        self,
        key: str,
        default: Path | None = None,
        *,
        resolve_relative: bool = True,
    ) -> Path | None:
        """Đọc biến cấu hình dạng đường dẫn và chuẩn hóa bằng pathlib.Path."""
        raw = self.get(key)
        if raw is None or not raw.strip():
            return default
        path = Path(raw.strip()).expanduser()
        if resolve_relative and not path.is_absolute():
            path = get_base_dir() / path
        return path

    def get_list(
        self,
        key: str,
        default: Sequence[str] = (),
        *,
        sep: str = ",",
    ) -> list[str]:
        """Đọc biến cấu hình dạng danh sách phân tách bởi ký tự sep."""
        raw = self.get(key)
        if raw is None or not raw.strip():
            return list(default)
        return [item.strip() for item in raw.split(sep) if item.strip()]

    def missing_keys(self, keys: Sequence[str]) -> list[str]:
        """Trả về danh sách các biến bị thiếu hoặc đang có giá trị rỗng."""
        return [key for key in keys if not (self.get(key) or "").strip()]

    def validate_required(self, keys: Sequence[str]) -> None:
        """Kiểm tra đồng loạt các biến bắt buộc, ném lỗi nếu có biến bị thiếu."""
        missing = self.missing_keys(keys)
        if missing:
            raise SettingsValidationError(
                f"Thiếu các biến cấu hình bắt buộc: {', '.join(missing)}"
            )

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        return self.get(key) is not None

    def __getitem__(self, key: str) -> str:
        value = self.get(key)
        if value is None:
            raise KeyError(key)
        return value

    def __len__(self) -> int:
        with self._lock:
            return len(self._values)

    def __iter__(self) -> Iterator[str]:
        return iter(self.keys())

    def __repr__(self) -> str:
        with self._lock:
            return (
                f"EnvSettings(env_path={str(self._env_path)!r}, "
                f"loaded={self._is_loaded}, "
                f"keys={len(self._values)}, "
                f"values={self.to_safe_dict()!r})"
            )


Settings = EnvSettings


def get_settings(
    env_path: Path | str | None = None,
    *,
    use_os_environ: bool = True,
    override_environ: bool = False,
    export_to_environ: bool = False,
    strict: bool = False,
    encoding: str = "utf-8-sig",
    reload: bool = False,
) -> EnvSettings:
    """Hàm tiện ích trả về instance Singleton dùng chung của EnvSettings."""
    return EnvSettings.get_instance(
        env_path=env_path,
        use_os_environ=use_os_environ,
        override_environ=override_environ,
        export_to_environ=export_to_environ,
        strict=strict,
        encoding=encoding,
        reload=reload,
    )


__all__ = [
    "EnvSettings",
    "Settings",
    "SettingsError",
    "SettingsFileNotFoundError",
    "SettingsValidationError",
    "get_base_dir",
    "get_default_env_path",
    "get_settings",
    "is_sensitive_key",
    "is_uri_key",
    "mask_secret",
    "mask_uri_credentials",
    "mask_value",
]
