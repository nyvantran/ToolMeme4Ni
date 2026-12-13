"""Module tích hợp AI (Google GenAI SDK) cho ToolMeme."""

from __future__ import annotations

from .model import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_MAX_GIF_FRAMES,
    BatchEmbeddingResult,
    FileEmbeddingFailure,
    FileEmbeddingResult,
)
from .service import (
    SUPPORTED_IMAGE_MIME_TYPES,
    SUPPORTED_MEDIA_MIME_TYPES,
    SUPPORTED_VIDEO_MIME_TYPES,
    AIService,
    AIServiceError,
)

__all__ = [
    "AIService",
    "AIServiceError",
    "BatchEmbeddingResult",
    "DEFAULT_EMBEDDING_MODEL",
    "DEFAULT_MAX_GIF_FRAMES",
    "FileEmbeddingFailure",
    "FileEmbeddingResult",
    "SUPPORTED_IMAGE_MIME_TYPES",
    "SUPPORTED_MEDIA_MIME_TYPES",
    "SUPPORTED_VIDEO_MIME_TYPES",
]
