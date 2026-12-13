"""Các hằng số cấu hình mặc định và dataclass kết quả cho dịch vụ AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from google.genai import types

DEFAULT_EMBEDDING_MODEL: str = "gemini-embedding-2"
DEFAULT_INLINE_MAX_BYTES: int = 15 * 1024 * 1024
DEFAULT_MAX_INLINE_BATCH_BYTES: int = 14 * 1024 * 1024
DEFAULT_SYNC_BATCH_SIZE: int = 16
DEFAULT_MAX_GIF_FRAMES: int = 6

DEFAULT_FILE_POLL_INTERVAL: float = 2.0
DEFAULT_FILE_POLL_TIMEOUT: float = 180.0
DEFAULT_BATCH_POLL_INTERVAL: float = 5.0
DEFAULT_BATCH_POLL_TIMEOUT: float = 3600.0


@dataclass(frozen=True)
class FileEmbeddingResult:
    """Kết quả vector embedding cho một file ảnh, GIF hoặc video."""

    file_path: Path
    mime_type: str
    embedding: list[float]
    model: str
    used_files_api: bool = False
    frames_embedded: int = 1


@dataclass(frozen=True)
class FileEmbeddingFailure:
    """Thông tin lỗi khi xử lý nhúng một file cụ thể."""

    file_path: Path
    error: str


@dataclass(frozen=True)
class BatchEmbeddingResult:
    """Kết quả tổng hợp của một lần nhúng batch (đồng bộ hoặc Batch API)."""

    succeeded: list[FileEmbeddingResult] = field(default_factory=list)
    failed: list[FileEmbeddingFailure] = field(default_factory=list)
    batch_job: types.BatchJob | None = None
    uploaded_file_names: tuple[str, ...] = ()

    @property
    def total_count(self) -> int:
        """Tổng số file đã có kết quả thành công hoặc thất bại."""
        return len(self.succeeded) + len(self.failed)

    @property
    def success_count(self) -> int:
        """Số lượng file nhúng thành công."""
        return len(self.succeeded)

    @property
    def failure_count(self) -> int:
        """Số lượng file gặp lỗi."""
        return len(self.failed)

    @property
    def has_failures(self) -> bool:
        """Cho biết có file nào bị lỗi trong batch hay không."""
        return bool(self.failed)

    @property
    def embeddings_by_path(self) -> dict[Path, list[float]]:
        """Ánh xạ đường dẫn file sang vector embedding tương ứng."""
        return {item.file_path: item.embedding for item in self.succeeded}


@dataclass(frozen=True)
class _PreparedFileContent:
    """Dữ liệu Content đã chuẩn bị sẵn sàng gửi lên Google GenAI API."""

    file_path: Path
    mime_type: str
    content: types.Content
    inline_bytes: int
    uploaded_file_names: tuple[str, ...]
    frames_embedded: int
