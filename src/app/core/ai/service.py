"""Dịch vụ AI (Google GenAI SDK) quản lý theo mô hình Singleton cho ToolMeme."""

from __future__ import annotations

import io
import logging
import os
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar, Final

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image, UnidentifiedImageError

from .model import (
    DEFAULT_BATCH_POLL_INTERVAL,
    DEFAULT_BATCH_POLL_TIMEOUT,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_FILE_POLL_INTERVAL,
    DEFAULT_FILE_POLL_TIMEOUT,
    DEFAULT_INLINE_MAX_BYTES,
    DEFAULT_MAX_GIF_FRAMES,
    DEFAULT_MAX_INLINE_BATCH_BYTES,
    DEFAULT_SYNC_BATCH_SIZE,
    BatchEmbeddingResult,
    FileEmbeddingFailure,
    FileEmbeddingResult,
    _PreparedFileContent,
)

logger = logging.getLogger(__name__)

MAX_ALLOWED_GIF_FRAMES: int = 6

SUPPORTED_IMAGE_MIME_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".avif": "image/avif",
}

SUPPORTED_VIDEO_MIME_TYPES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".mpeg": "video/mpeg",
    ".mpg": "video/mpeg",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska",
}

SUPPORTED_MEDIA_MIME_TYPES: dict[str, str] = {
    **SUPPORTED_IMAGE_MIME_TYPES,
    **SUPPORTED_VIDEO_MIME_TYPES,
}

_TERMINAL_BATCH_STATES: frozenset[types.JobState] = frozenset(
    {
        types.JobState.JOB_STATE_SUCCEEDED,
        types.JobState.JOB_STATE_PARTIALLY_SUCCEEDED,
        types.JobState.JOB_STATE_FAILED,
        types.JobState.JOB_STATE_CANCELLED,
        types.JobState.JOB_STATE_EXPIRED,
    }
)

_UNSET: Final[object] = object()


class AIServiceError(Exception):
    """Ngoại lệ chung cho các lỗi từ AIService."""


def _mask_api_key(api_key: str | None) -> str:
    """Che API key khi hiển thị trong repr hoặc thông điệp chẩn đoán."""
    if not api_key:
        return ""
    if len(api_key) < 4:
        return "***"
    return f"***{api_key[-4:]}"


def _validate_max_gif_frames(max_gif_frames: int) -> int:
    """Kiểm tra giới hạn số frame GIF hợp lệ (1..6) cho gemini-embedding-2."""
    if (
        isinstance(max_gif_frames, bool)
        or not isinstance(max_gif_frames, int)
        or not (1 <= max_gif_frames <= MAX_ALLOWED_GIF_FRAMES)
    ):
        raise AIServiceError(
            f"max_gif_frames phải là số nguyên trong khoảng 1..{MAX_ALLOWED_GIF_FRAMES}."
        )
    return max_gif_frames


def _sample_frame_indices(total_frames: int, max_frames: int) -> list[int]:
    """Chọn các chỉ số frame phân bố đều, luôn giữ frame đầu và cuối khi >= 2."""
    if total_frames <= 1 or max_frames <= 1:
        return [0]
    if total_frames <= max_frames:
        return list(range(total_frames))
    return list(
        dict.fromkeys(
            round(i * (total_frames - 1) / (max_frames - 1))
            for i in range(max_frames)
        )
    )


def _extract_gif_frames_as_png(file_path: Path, max_frames: int) -> list[bytes]:
    """Đọc file GIF (tĩnh/động), ghép tuần tự các frame và xuất PNG bytes."""
    frames_limit = _validate_max_gif_frames(max_frames)
    png_frames: list[bytes] = []
    try:
        with Image.open(file_path) as img:
            total_frames = max(1, int(getattr(img, "n_frames", 1)))
            target_indices = set(_sample_frame_indices(total_frames, frames_limit))
            # Duyệt tuần tự qua từng frame để Pillow compositing đúng các frame delta.
            for frame_idx in range(total_frames):
                img.seek(frame_idx)
                if frame_idx not in target_indices:
                    continue
                rgba_frame = img.convert("RGBA")
                buf = io.BytesIO()
                rgba_frame.save(buf, format="PNG", optimize=True)
                png_frames.append(buf.getvalue())
    except (UnidentifiedImageError, OSError, ValueError, EOFError) as exc:
        raise AIServiceError(
            f"Không thể đọc file GIF '{file_path.name}': {exc}"
        ) from exc

    if not png_frames:
        raise AIServiceError(
            f"Không trích xuất được khung hình nào từ file GIF '{file_path.name}'."
        )
    return png_frames


def _format_api_error(exc: Exception) -> str:
    """Chuẩn hóa thông điệp lỗi API mà không làm lộ thông tin nhạy cảm."""
    if isinstance(exc, genai_errors.APIError):
        if exc.message:
            return f"Lỗi API ({exc.code}): {exc.message}"
        return f"Lỗi API ({exc.code}): {exc}"
    return str(exc)


class AIService:
    """Singleton service quản lý Google GenAI client và tạo embedding ảnh/GIF/video."""

    _instance: ClassVar[AIService | None] = None
    _lock: ClassVar[threading.RLock] = threading.RLock()

    def __new__(cls, *args: Any, **kwargs: Any) -> AIService:
        with cls._lock:
            if cls._instance is None:
                instance = super().__new__(cls)
                instance._initialized = False
                cls._instance = instance
            return cls._instance

    def __init__(
        self,
        api_key: str | None | object = _UNSET,
        model: str | object = _UNSET,
        output_dimensionality: int | None | object = _UNSET,
        inline_max_bytes: int | object = _UNSET,
        max_gif_frames: int | object = _UNSET,
    ) -> None:
        with self._lock:
            if not getattr(self, "_initialized", False):
                self._api_key: str | None = None
                self._model: str = DEFAULT_EMBEDDING_MODEL
                self._output_dimensionality: int | None = None
                self._inline_max_bytes: int = DEFAULT_INLINE_MAX_BYTES
                self._max_gif_frames: int = DEFAULT_MAX_GIF_FRAMES
                self._client: genai.Client | None = None
                self._initialized = True

            has_updates = any(
                param is not _UNSET
                for param in (
                    api_key,
                    model,
                    output_dimensionality,
                    inline_max_bytes,
                    max_gif_frames,
                )
            )
            if has_updates:
                self.configure(
                    api_key=api_key,
                    model=model,
                    output_dimensionality=output_dimensionality,
                    inline_max_bytes=inline_max_bytes,
                    max_gif_frames=max_gif_frames,
                )

    @classmethod
    def get_instance(
        cls,
        api_key: str | None | object = _UNSET,
        model: str | object = _UNSET,
        output_dimensionality: int | None | object = _UNSET,
        inline_max_bytes: int | object = _UNSET,
        max_gif_frames: int | object = _UNSET,
    ) -> AIService:
        """Lấy instance Singleton duy nhất của AIService."""
        return cls(
            api_key=api_key,
            model=model,
            output_dimensionality=output_dimensionality,
            inline_max_bytes=inline_max_bytes,
            max_gif_frames=max_gif_frames,
        )

    @classmethod
    def reset_instance(cls) -> None:
        """Đặt lại instance Singleton (chủ yếu phục vụ kiểm thử hoặc khởi tạo lại)."""
        with cls._lock:
            if cls._instance is not None:
                cls._instance._close_client()
                cls._instance = None

    def _close_client(self) -> None:
        """Đóng client hiện tại nếu có hỗ trợ close()."""
        client = getattr(self, "_client", None)
        self._client = None
        if client is not None and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                logger.debug("Bỏ qua lỗi khi đóng Google GenAI client.", exc_info=True)

    def configure(
        self,
        *,
        api_key: str | None | object = _UNSET,
        model: str | object = _UNSET,
        output_dimensionality: int | None | object = _UNSET,
        inline_max_bytes: int | object = _UNSET,
        max_gif_frames: int | object = _UNSET,
    ) -> None:
        """Cập nhật cấu hình động cho AIService; tự làm mới client khi API key đổi."""
        with self._lock:
            if api_key is not _UNSET:
                if api_key is None:
                    normalized_key: str | None = None
                elif isinstance(api_key, str):
                    normalized_key = api_key.strip() or None
                else:
                    raise AIServiceError("API key phải là chuỗi hoặc None.")
                if normalized_key != self._api_key:
                    self._api_key = normalized_key
                    self._close_client()

            if model is not _UNSET:
                if not isinstance(model, str) or not model.strip():
                    raise AIServiceError("Tên model embedding không được để trống.")
                self._model = model.strip()

            if output_dimensionality is not _UNSET:
                if output_dimensionality is not None and (
                    isinstance(output_dimensionality, bool)
                    or not isinstance(output_dimensionality, int)
                    or output_dimensionality <= 0
                ):
                    raise AIServiceError(
                        "output_dimensionality phải là số nguyên dương hoặc None."
                    )
                self._output_dimensionality = output_dimensionality

            if inline_max_bytes is not _UNSET:
                if (
                    isinstance(inline_max_bytes, bool)
                    or not isinstance(inline_max_bytes, int)
                    or inline_max_bytes <= 0
                ):
                    raise AIServiceError("inline_max_bytes phải là số nguyên dương.")
                self._inline_max_bytes = inline_max_bytes

            if max_gif_frames is not _UNSET:
                if not isinstance(max_gif_frames, int):
                    raise AIServiceError(
                        f"max_gif_frames phải là số nguyên trong khoảng 1..{MAX_ALLOWED_GIF_FRAMES}."
                    )
                self._max_gif_frames = _validate_max_gif_frames(max_gif_frames)

    def _resolve_api_key(self) -> str | None:
        """Lấy API key từ cấu hình nội bộ hoặc biến môi trường chuẩn của Gemini."""
        if self._api_key:
            return self._api_key
        for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            env_value = os.environ.get(env_name, "").strip()
            if env_value:
                return env_value
        return None

    def is_configured(self) -> bool:
        """Kiểm tra xem dịch vụ đã có API key hợp lệ hay chưa."""
        with self._lock:
            return bool(self._resolve_api_key())

    @property
    def model(self) -> str:
        """Model embedding mặc định hiện tại."""
        with self._lock:
            return self._model

    @property
    def output_dimensionality(self) -> int | None:
        """Số chiều vector đầu ra mặc định (nếu có cấu hình)."""
        with self._lock:
            return self._output_dimensionality

    @property
    def inline_max_bytes(self) -> int:
        """Ngưỡng dung lượng bytes tối đa để gửi inline trước khi dùng Files API."""
        with self._lock:
            return self._inline_max_bytes

    @property
    def max_gif_frames(self) -> int:
        """Số khung hình tối đa trích xuất từ mỗi file GIF động."""
        with self._lock:
            return self._max_gif_frames

    @property
    def client(self) -> genai.Client:
        """Trả về Google GenAI Client (khởi tạo lười và an toàn đa luồng)."""
        with self._lock:
            if self._client is None:
                effective_key = self._resolve_api_key()
                if not effective_key:
                    raise AIServiceError(
                        "Chưa cấu hình API Key cho Google GenAI. "
                        "Vui lòng thiết lập API Key trong Cài đặt hoặc biến môi trường GEMINI_API_KEY."
                    )
                try:
                    self._client = genai.Client(api_key=effective_key)
                except Exception as exc:
                    raise AIServiceError(
                        f"Không thể khởi tạo Google GenAI client: {exc}"
                    ) from exc
            return self._client

    def __repr__(self) -> str:
        with self._lock:
            return (
                f"AIService(model={self._model!r}, "
                f"api_key={_mask_api_key(self._api_key)!r}, "
                f"configured={bool(self._resolve_api_key())})"
            )

    @staticmethod
    def _validate_file(file_path: Path | str) -> tuple[Path, str, int]:
        """Xác thực đường dẫn tồn tại, không rỗng và thuộc định dạng ảnh/GIF/video hỗ trợ."""
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise AIServiceError(f"File không tồn tại hoặc không hợp lệ: {path}")

        try:
            size_bytes = path.stat().st_size
        except OSError as exc:
            raise AIServiceError(
                f"Không thể đọc thông tin file '{path.name}': {exc}"
            ) from exc

        if size_bytes <= 0:
            raise AIServiceError(f"File rỗng, không thể nhúng: {path.name}")

        mime_type = SUPPORTED_MEDIA_MIME_TYPES.get(path.suffix.lower())
        if mime_type is None:
            raise AIServiceError(
                f"Định dạng file không được hỗ trợ ('{path.suffix}'): {path.name}"
            )
        return path, mime_type, size_bytes

    def _build_embed_config(
        self,
        *,
        task_type: str | None,
        output_dimensionality: int | None,
    ) -> types.EmbedContentConfig | None:
        """Tạo cấu hình EmbedContentConfig nếu có tham số tùy chỉnh."""
        dim = (
            output_dimensionality
            if output_dimensionality is not None
            else self._output_dimensionality
        )
        if dim is not None and (
            isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0
        ):
            raise AIServiceError("output_dimensionality phải là số nguyên dương.")
        if task_type is None and dim is None:
            return None
        return types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=dim,
        )

    def _wait_for_file_active(
        self,
        uploaded_file: types.File,
        *,
        poll_interval: float = DEFAULT_FILE_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_FILE_POLL_TIMEOUT,
    ) -> types.File:
        """Chờ file trên Gemini Files API chuyển sang trạng thái ACTIVE."""
        current = uploaded_file
        if not current.name:
            raise AIServiceError("Files API không trả về tên file hợp lệ sau khi upload.")

        deadline = time.monotonic() + max(0.0, poll_timeout)
        while current.state == types.FileState.PROCESSING:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AIServiceError(
                    f"Hết thời gian chờ file '{current.name}' xử lý trên Files API."
                )
            if poll_interval > 0:
                time.sleep(min(poll_interval, remaining))
            current = self.client.files.get(name=current.name)

        if current.state == types.FileState.FAILED:
            err_detail = (
                getattr(current.error, "message", None) or str(current.error)
                if getattr(current, "error", None)
                else "không rõ nguyên nhân"
            )
            raise AIServiceError(
                f"Files API xử lý file '{current.name}' thất bại: {err_detail}"
            )

        if not current.uri:
            raise AIServiceError(
                f"Files API không trả về URI cho file '{current.name}'."
            )
        return current

    def _upload_stream_and_wait(
        self,
        stream: io.IOBase,
        mime_type: str,
    ) -> tuple[types.Part, str]:
        """Upload binary stream qua Files API và chờ file sẵn sàng để nhúng."""
        # Truyền binary stream thay vì Path để tránh lỗi encoding HTTP header trên Windows với tên file tiếng Việt.
        uploaded: types.File | None = None
        try:
            uploaded = self.client.files.upload(
                file=stream,
                config=types.UploadFileConfig(mime_type=mime_type),
            )
            active = self._wait_for_file_active(uploaded)
            part = types.Part.from_uri(
                file_uri=active.uri,
                mime_type=active.mime_type or mime_type,
            )
            assert active.name is not None
            return part, active.name
        except AIServiceError:
            if uploaded is not None and getattr(uploaded, "name", None):
                self._cleanup_uploaded_files((uploaded.name,))
            raise
        except genai_errors.APIError as exc:
            if uploaded is not None and getattr(uploaded, "name", None):
                self._cleanup_uploaded_files((uploaded.name,))
            raise AIServiceError(_format_api_error(exc)) from exc
        except Exception as exc:
            if uploaded is not None and getattr(uploaded, "name", None):
                self._cleanup_uploaded_files((uploaded.name,))
            raise AIServiceError(f"Lỗi khi tải file lên Files API: {exc}") from exc

    def _cleanup_uploaded_files(self, file_names: Sequence[str]) -> None:
        """Xóa best-effort các file tạm đã upload lên Files API."""
        for name in file_names:
            try:
                self.client.files.delete(name=name)
            except Exception:
                logger.warning(
                    "Không thể xóa file tạm '%s' trên Files API.",
                    name,
                    exc_info=True,
                )

    def _prepare_file_content(
        self,
        path: Path,
        mime_type: str,
        size_bytes: int,
        *,
        force_files_api: bool = False,
        max_gif_frames: int | None = None,
    ) -> _PreparedFileContent:
        """Chuẩn bị types.Content cho 1 file (hỗ trợ inline, Files API và GIF đa frame)."""
        if mime_type == "image/gif":
            frames_limit = (
                _validate_max_gif_frames(max_gif_frames)
                if max_gif_frames is not None
                else self.max_gif_frames
            )
            png_frames = _extract_gif_frames_as_png(path, frames_limit)
            total_png_bytes = sum(len(frame) for frame in png_frames)

            if not force_files_api and total_png_bytes <= self.inline_max_bytes:
                parts = [
                    types.Part.from_bytes(data=frame_bytes, mime_type="image/png")
                    for frame_bytes in png_frames
                ]
                return _PreparedFileContent(
                    file_path=path,
                    mime_type=mime_type,
                    content=types.Content(parts=parts),
                    inline_bytes=total_png_bytes,
                    uploaded_file_names=(),
                    frames_embedded=len(parts),
                )

            uploaded_names: list[str] = []
            parts = []
            try:
                for frame_bytes in png_frames:
                    part, remote_name = self._upload_stream_and_wait(
                        io.BytesIO(frame_bytes),
                        "image/png",
                    )
                    uploaded_names.append(remote_name)
                    parts.append(part)
            except Exception:
                self._cleanup_uploaded_files(uploaded_names)
                raise

            return _PreparedFileContent(
                file_path=path,
                mime_type=mime_type,
                content=types.Content(parts=parts),
                inline_bytes=0,
                uploaded_file_names=tuple(uploaded_names),
                frames_embedded=len(parts),
            )

        if not force_files_api and size_bytes <= self.inline_max_bytes:
            try:
                raw_bytes = path.read_bytes()
            except OSError as exc:
                raise AIServiceError(
                    f"Không thể đọc dữ liệu file '{path.name}': {exc}"
                ) from exc
            part = types.Part.from_bytes(data=raw_bytes, mime_type=mime_type)
            return _PreparedFileContent(
                file_path=path,
                mime_type=mime_type,
                content=types.Content(parts=[part]),
                inline_bytes=len(raw_bytes),
                uploaded_file_names=(),
                frames_embedded=1,
            )

        try:
            with path.open("rb") as fh:
                part, remote_name = self._upload_stream_and_wait(fh, mime_type)
        except AIServiceError:
            raise
        except OSError as exc:
            raise AIServiceError(
                f"Không thể mở file '{path.name}' để tải lên: {exc}"
            ) from exc

        return _PreparedFileContent(
            file_path=path,
            mime_type=mime_type,
            content=types.Content(parts=[part]),
            inline_bytes=0,
            uploaded_file_names=(remote_name,),
            frames_embedded=1,
        )

    @staticmethod
    def _extract_single_embedding(
        response: types.EmbedContentResponse,
        file_path: Path,
    ) -> list[float]:
        """Trích xuất vector embedding từ phản hồi embed_content đơn."""
        embeddings = response.embeddings or []
        if not embeddings or not embeddings[0].values:
            raise AIServiceError(
                f"API không trả về vector embedding hợp lệ cho file '{file_path.name}'."
            )
        return list(embeddings[0].values)

    def embed_file(
        self,
        file_path: Path | str,
        *,
        model: str | None = None,
        task_type: str | None = None,
        output_dimensionality: int | None = None,
        force_files_api: bool = False,
        max_gif_frames: int | None = None,
    ) -> FileEmbeddingResult:
        """Nhúng một file ảnh, GIF hoặc video thành vector embedding."""
        path, mime_type, size_bytes = self._validate_file(file_path)
        target_model = (model if model is not None else self.model).strip()
        if not target_model:
            raise AIServiceError("Tên model embedding không được để trống.")

        embed_config = self._build_embed_config(
            task_type=task_type,
            output_dimensionality=output_dimensionality,
        )
        # Đảm bảo client sẵn sàng trước khi upload file lên Files API.
        client = self.client

        prepared = self._prepare_file_content(
            path,
            mime_type,
            size_bytes,
            force_files_api=force_files_api,
            max_gif_frames=max_gif_frames,
        )
        try:
            response = client.models.embed_content(
                model=target_model,
                contents=prepared.content,
                config=embed_config,
            )
            vector = self._extract_single_embedding(response, path)
            return FileEmbeddingResult(
                file_path=path,
                mime_type=mime_type,
                embedding=vector,
                model=target_model,
                used_files_api=bool(prepared.uploaded_file_names),
                frames_embedded=prepared.frames_embedded,
            )
        except AIServiceError:
            raise
        except genai_errors.APIError as exc:
            raise AIServiceError(_format_api_error(exc)) from exc
        except Exception as exc:
            raise AIServiceError(
                f"Lỗi không mong muốn khi nhúng file '{path.name}': {exc}"
            ) from exc
        finally:
            self._cleanup_uploaded_files(prepared.uploaded_file_names)

    def _embed_sync_chunk(
        self,
        chunk: Sequence[_PreparedFileContent],
        *,
        model: str,
        embed_config: types.EmbedContentConfig | None,
    ) -> tuple[list[FileEmbeddingResult], list[FileEmbeddingFailure]]:
        """Nhúng đồng bộ một chunk; tự fallback từng file nếu gặp lỗi 4xx để cô lập lỗi."""
        succeeded: list[FileEmbeddingResult] = []
        failed: list[FileEmbeddingFailure] = []

        try:
            # Bọc mỗi item trong một Content riêng biệt để gemini-embedding-2 trả về N vector độc lập.
            response = self.client.models.embed_content(
                model=model,
                contents=[item.content for item in chunk],
                config=embed_config,
            )
            embeddings = response.embeddings or []
            if len(embeddings) != len(chunk):
                raise AIServiceError(
                    f"Số lượng vector trả về ({len(embeddings)}) không khớp số file ({len(chunk)})."
                )
            for item, emb in zip(chunk, embeddings):
                if not emb.values:
                    failed.append(
                        FileEmbeddingFailure(
                            file_path=item.file_path,
                            error="API trả về vector embedding rỗng.",
                        )
                    )
                else:
                    succeeded.append(
                        FileEmbeddingResult(
                            file_path=item.file_path,
                            mime_type=item.mime_type,
                            embedding=list(emb.values),
                            model=model,
                            used_files_api=bool(item.uploaded_file_names),
                            frames_embedded=item.frames_embedded,
                        )
                    )
            return succeeded, failed
        except genai_errors.ClientError as exc:
            if len(chunk) > 1 and exc.code not in (401, 403):
                for item in chunk:
                    try:
                        single_resp = self.client.models.embed_content(
                            model=model,
                            contents=item.content,
                            config=embed_config,
                        )
                        vector = self._extract_single_embedding(
                            single_resp, item.file_path
                        )
                        succeeded.append(
                            FileEmbeddingResult(
                                file_path=item.file_path,
                                mime_type=item.mime_type,
                                embedding=vector,
                                model=model,
                                used_files_api=bool(item.uploaded_file_names),
                                frames_embedded=item.frames_embedded,
                            )
                        )
                    except Exception as single_exc:
                        failed.append(
                            FileEmbeddingFailure(
                                file_path=item.file_path,
                                error=_format_api_error(single_exc),
                            )
                        )
                return succeeded, failed

            err_msg = _format_api_error(exc)
            failed.extend(
                FileEmbeddingFailure(file_path=item.file_path, error=err_msg)
                for item in chunk
            )
            return succeeded, failed
        except Exception as exc:
            err_msg = _format_api_error(exc)
            failed.extend(
                FileEmbeddingFailure(file_path=item.file_path, error=err_msg)
                for item in chunk
            )
            return succeeded, failed

    def _embed_batch_sync(
        self,
        valid_files: Sequence[tuple[Path, str, int]],
        failed: list[FileEmbeddingFailure],
        *,
        model: str,
        embed_config: types.EmbedContentConfig | None,
        batch_size: int,
        max_inline_batch_bytes: int,
        max_gif_frames: int | None,
    ) -> BatchEmbeddingResult:
        """Thực thi nhúng batch đồng bộ theo chunk và cô lập lỗi từng file."""
        succeeded: list[FileEmbeddingResult] = []
        current_chunk: list[_PreparedFileContent] = []
        current_inline_bytes = 0

        def _flush_chunk() -> None:
            nonlocal current_chunk, current_inline_bytes
            if not current_chunk:
                return
            chunk_to_run = current_chunk
            current_chunk = []
            current_inline_bytes = 0
            try:
                chunk_ok, chunk_fail = self._embed_sync_chunk(
                    chunk_to_run,
                    model=model,
                    embed_config=embed_config,
                )
                succeeded.extend(chunk_ok)
                failed.extend(chunk_fail)
            finally:
                for item in chunk_to_run:
                    self._cleanup_uploaded_files(item.uploaded_file_names)

        try:
            for path, mime_type, size_bytes in valid_files:
                try:
                    prepared = self._prepare_file_content(
                        path,
                        mime_type,
                        size_bytes,
                        max_gif_frames=max_gif_frames,
                    )
                except Exception as exc:
                    failed.append(
                        FileEmbeddingFailure(
                            file_path=path,
                            error=_format_api_error(exc),
                        )
                    )
                    continue

                exceeds_count = len(current_chunk) >= batch_size
                exceeds_bytes = (
                    prepared.inline_bytes > 0
                    and current_inline_bytes + prepared.inline_bytes
                    > max_inline_batch_bytes
                )
                if current_chunk and (exceeds_count or exceeds_bytes):
                    _flush_chunk()

                current_chunk.append(prepared)
                current_inline_bytes += prepared.inline_bytes

            _flush_chunk()
        finally:
            for item in current_chunk:
                self._cleanup_uploaded_files(item.uploaded_file_names)

        return BatchEmbeddingResult(succeeded=succeeded, failed=failed)

    def _poll_batch_job(
        self,
        job_name: str,
        *,
        poll_interval: float,
        poll_timeout: float,
    ) -> types.BatchJob:
        """Theo dõi tiến trình Batch Job cho đến khi đạt trạng thái kết thúc."""
        current = self.client.batches.get(name=job_name)
        deadline = time.monotonic() + max(0.0, poll_timeout)

        while current.state not in _TERMINAL_BATCH_STATES:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AIServiceError(
                    f"Hết thời gian chờ Batch Job '{job_name}' hoàn thành."
                )
            if poll_interval > 0:
                time.sleep(min(poll_interval, remaining))
            current = self.client.batches.get(name=job_name)

        return current

    def _embed_batch_async_job(
        self,
        valid_files: Sequence[tuple[Path, str, int]],
        failed: list[FileEmbeddingFailure],
        *,
        model: str,
        embed_config: types.EmbedContentConfig | None,
        max_gif_frames: int | None,
        wait_for_batch: bool,
        display_name: str | None,
        poll_interval: float,
        poll_timeout: float,
    ) -> BatchEmbeddingResult:
        """Tạo Async Batch Embedding Job qua client.batches.create_embeddings."""
        prepared_items: list[_PreparedFileContent] = []
        uploaded_names: list[str] = []

        try:
            for path, mime_type, size_bytes in valid_files:
                try:
                    prepared = self._prepare_file_content(
                        path,
                        mime_type,
                        size_bytes,
                        max_gif_frames=max_gif_frames,
                    )
                except Exception as exc:
                    failed.append(
                        FileEmbeddingFailure(
                            file_path=path,
                            error=_format_api_error(exc),
                        )
                    )
                    continue
                prepared_items.append(prepared)
                uploaded_names.extend(prepared.uploaded_file_names)

            if not prepared_items:
                return BatchEmbeddingResult(succeeded=[], failed=failed)

            batch_config: types.CreateEmbeddingsBatchJobConfig | None = (
                types.CreateEmbeddingsBatchJobConfig(display_name=display_name)
                if display_name
                else None
            )
            src = types.EmbeddingsBatchJobSource(
                inlined_requests=types.EmbedContentBatch(
                    contents=[item.content for item in prepared_items],
                    config=embed_config,
                )
            )
            try:
                job = self.client.batches.create_embeddings(
                    model=model,
                    src=src,
                    config=batch_config,
                )
            except Exception as exc:
                self._cleanup_uploaded_files(uploaded_names)
                err_msg = _format_api_error(exc)
                failed.extend(
                    FileEmbeddingFailure(file_path=item.file_path, error=err_msg)
                    for item in prepared_items
                )
                return BatchEmbeddingResult(succeeded=[], failed=failed)
        except Exception:
            self._cleanup_uploaded_files(uploaded_names)
            raise

        if not wait_for_batch:
            return BatchEmbeddingResult(
                succeeded=[],
                failed=failed,
                batch_job=job,
                uploaded_file_names=tuple(uploaded_names),
            )

        succeeded: list[FileEmbeddingResult] = []
        final_job = job
        try:
            if not job.name:
                raise AIServiceError("Batch Job không có tên định danh để theo dõi.")
            final_job = self._poll_batch_job(
                job.name,
                poll_interval=poll_interval,
                poll_timeout=poll_timeout,
            )

            if final_job.state in (
                types.JobState.JOB_STATE_FAILED,
                types.JobState.JOB_STATE_CANCELLED,
                types.JobState.JOB_STATE_EXPIRED,
            ):
                job_err = (
                    getattr(final_job.error, "message", None)
                    or str(final_job.error)
                    if getattr(final_job, "error", None)
                    else f"Batch Job kết thúc ở trạng thái {final_job.state}."
                )
                failed.extend(
                    FileEmbeddingFailure(file_path=item.file_path, error=job_err)
                    for item in prepared_items
                )
                return BatchEmbeddingResult(
                    succeeded=[],
                    failed=failed,
                    batch_job=final_job,
                )

            responses = (
                final_job.dest.inlined_embed_content_responses
                if final_job.dest is not None
                else None
            ) or []
            for idx, item in enumerate(prepared_items):
                if idx >= len(responses):
                    failed.append(
                        FileEmbeddingFailure(
                            file_path=item.file_path,
                            error="Batch Job không trả về kết quả cho mục này.",
                        )
                    )
                    continue
                inlined_resp = responses[idx]
                if inlined_resp.error is not None:
                    item_err = (
                        getattr(inlined_resp.error, "message", None)
                        or str(inlined_resp.error)
                    )
                    failed.append(
                        FileEmbeddingFailure(file_path=item.file_path, error=item_err)
                    )
                    continue
                embedding_obj = (
                    inlined_resp.response.embedding
                    if inlined_resp.response is not None
                    else None
                )
                values = embedding_obj.values if embedding_obj is not None else None
                if not values:
                    failed.append(
                        FileEmbeddingFailure(
                            file_path=item.file_path,
                            error="Batch Job trả về vector embedding rỗng.",
                        )
                    )
                    continue
                succeeded.append(
                    FileEmbeddingResult(
                        file_path=item.file_path,
                        mime_type=item.mime_type,
                        embedding=list(values),
                        model=model,
                        used_files_api=bool(item.uploaded_file_names),
                        frames_embedded=item.frames_embedded,
                    )
                )
        except Exception as exc:
            err_msg = _format_api_error(exc)
            failed.extend(
                FileEmbeddingFailure(file_path=item.file_path, error=err_msg)
                for item in prepared_items
            )
        finally:
            self._cleanup_uploaded_files(uploaded_names)

        return BatchEmbeddingResult(
            succeeded=succeeded,
            failed=failed,
            batch_job=final_job,
        )

    def embed_batch(
        self,
        file_paths: Sequence[Path | str],
        *,
        model: str | None = None,
        task_type: str | None = None,
        output_dimensionality: int | None = None,
        batch_size: int = DEFAULT_SYNC_BATCH_SIZE,
        max_inline_batch_bytes: int = DEFAULT_MAX_INLINE_BATCH_BYTES,
        max_gif_frames: int | None = None,
        use_batch_api: bool = False,
        wait_for_batch: bool = False,
        display_name: str | None = None,
        poll_interval: float = DEFAULT_BATCH_POLL_INTERVAL,
        poll_timeout: float = DEFAULT_BATCH_POLL_TIMEOUT,
    ) -> BatchEmbeddingResult:
        """Nhúng theo batch danh sách file ảnh, GIF hoặc video."""
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise AIServiceError("batch_size phải là số nguyên >= 1.")
        if (
            isinstance(max_inline_batch_bytes, bool)
            or not isinstance(max_inline_batch_bytes, int)
            or max_inline_batch_bytes < 1
        ):
            raise AIServiceError("max_inline_batch_bytes phải là số nguyên >= 1.")
        if max_gif_frames is not None:
            _validate_max_gif_frames(max_gif_frames)

        target_model = (model if model is not None else self.model).strip()
        if not target_model:
            raise AIServiceError("Tên model embedding không được để trống.")

        embed_config = self._build_embed_config(
            task_type=task_type,
            output_dimensionality=output_dimensionality,
        )

        if not file_paths:
            return BatchEmbeddingResult()

        valid_files: list[tuple[Path, str, int]] = []
        failed: list[FileEmbeddingFailure] = []
        for raw_path in file_paths:
            try:
                valid_files.append(self._validate_file(raw_path))
            except AIServiceError as exc:
                failed.append(
                    FileEmbeddingFailure(file_path=Path(raw_path), error=str(exc))
                )

        if not valid_files:
            return BatchEmbeddingResult(succeeded=[], failed=failed)

        # Kiểm tra client sẵn sàng trước khi đọc/upload các file hợp lệ.
        _ = self.client

        if use_batch_api:
            return self._embed_batch_async_job(
                valid_files,
                failed,
                model=target_model,
                embed_config=embed_config,
                max_gif_frames=max_gif_frames,
                wait_for_batch=wait_for_batch,
                display_name=display_name,
                poll_interval=poll_interval,
                poll_timeout=poll_timeout,
            )

        return self._embed_batch_sync(
            valid_files,
            failed,
            model=target_model,
            embed_config=embed_config,
            batch_size=batch_size,
            max_inline_batch_bytes=max_inline_batch_bytes,
            max_gif_frames=max_gif_frames,
        )
