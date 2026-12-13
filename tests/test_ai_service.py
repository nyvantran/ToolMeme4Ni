"""Kiểm thử đơn vị offline cho AIService (Singleton, Multimodal & GIF Embedding)."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, patch

from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image

from src.app.core.ai import (
    DEFAULT_EMBEDDING_MODEL,
    AIService,
    AIServiceError,
    BatchEmbeddingResult,
)


def _create_gif(path: Path, colors: list[tuple[int, int, int]]) -> Path:
    """Tạo file GIF tĩnh (1 frame) hoặc GIF động (nhiều frame) hợp lệ để test."""
    frames = [Image.new("RGB", (16, 16), color=color) for color in colors]
    if len(frames) == 1:
        frames[0].save(path, format="GIF")
    else:
        frames[0].save(
            path,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=50,
            loop=0,
        )
    return path


def _make_embed_response(vectors: list[list[float]]) -> types.EmbedContentResponse:
    """Tạo EmbedContentResponse giả lập từ danh sách vector."""
    return types.EmbedContentResponse(
        embeddings=[types.ContentEmbedding(values=vec) for vec in vectors]
    )


class TestAIService(unittest.TestCase):
    """Kiểm thử toàn diện cho AIService dùng mock Google GenAI client."""

    def setUp(self) -> None:
        AIService.reset_instance()
        env_patcher = patch.dict(os.environ, {}, clear=False)
        env_patcher.start()
        self.addCleanup(env_patcher.stop)
        self.addCleanup(AIService.reset_instance)
        os.environ.pop("GEMINI_API_KEY", None)
        os.environ.pop("GOOGLE_API_KEY", None)

    def test_singleton_identity_and_reset(self) -> None:
        s1 = AIService(api_key="key-alpha-1234")
        s2 = AIService.get_instance()
        s3 = AIService()

        self.assertIs(s1, s2)
        self.assertIs(s2, s3)
        self.assertEqual(s3.model, DEFAULT_EMBEDDING_MODEL)

        AIService.reset_instance()
        s4 = AIService.get_instance(api_key="key-beta-5678")
        self.assertIsNot(s1, s4)

    def test_singleton_thread_safety(self) -> None:
        with ThreadPoolExecutor(max_workers=12) as pool:
            instances = list(
                pool.map(
                    lambda _: AIService.get_instance(api_key="shared-secret-9999"),
                    range(24),
                )
            )
        first = instances[0]
        for item in instances[1:]:
            self.assertIs(item, first)

    def test_dynamic_configuration_security_and_client_rebuild(self) -> None:
        service = AIService()
        self.assertFalse(service.is_configured())
        with self.assertRaises(AIServiceError):
            _ = service.client

        # Kiểm tra đọc key từ biến môi trường GEMINI_API_KEY
        os.environ["GEMINI_API_KEY"] = "env-secret-key-0001"
        self.assertTrue(service.is_configured())
        os.environ.pop("GEMINI_API_KEY", None)
        self.assertFalse(service.is_configured())

        first_secret = "AIzaSyFirstSecret1234"
        second_secret = "AIzaSySecondSecret5678"
        mock_client_1 = MagicMock()
        mock_client_2 = MagicMock()

        with patch(
            "src.app.core.ai.service.genai.Client",
            side_effect=[mock_client_1, mock_client_2],
        ) as client_ctor:
            service.configure(api_key=first_secret, output_dimensionality=768)
            self.assertTrue(service.is_configured())
            self.assertNotIn(first_secret, repr(service))
            self.assertIn("***1234", repr(service))

            c1 = service.client
            c1_again = service.client
            self.assertIs(c1, mock_client_1)
            self.assertIs(c1_again, mock_client_1)
            client_ctor.assert_called_once_with(api_key=first_secret)

            # Đổi API key phải đóng client cũ và tạo lại client mới khi truy cập
            service.configure(api_key=second_secret)
            mock_client_1.close.assert_called_once()
            self.assertNotIn(second_secret, repr(service))
            self.assertIn("***5678", repr(service))

            c2 = service.client
            self.assertIs(c2, mock_client_2)
            self.assertEqual(client_ctor.call_count, 2)
            client_ctor.assert_called_with(api_key=second_secret)

    def test_embed_file_inline_png_and_mp4_utf8_path(self) -> None:
        mock_client = MagicMock()
        mock_client.models.embed_content.side_effect = [
            _make_embed_response([[0.1, 0.2, 0.3]]),
            _make_embed_response([[0.4, 0.5, 0.6]]),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Thư mục tiếng Việt"
            root.mkdir(parents=True, exist_ok=True)
            img_path = root / "ảnh meme vui.png"
            vid_path = root / "video hài.mp4"
            img_path.write_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes")
            vid_path.write_bytes(b"fake-mp4-video-bytes")

            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaInline1234")
                img_res = service.embed_file(
                    img_path,
                    task_type="RETRIEVAL_DOCUMENT",
                    output_dimensionality=256,
                )
                vid_res = service.embed_file(vid_path)

        self.assertEqual(img_res.file_path, img_path)
        self.assertEqual(img_res.mime_type, "image/png")
        self.assertEqual(img_res.embedding, [0.1, 0.2, 0.3])
        self.assertEqual(img_res.model, DEFAULT_EMBEDDING_MODEL)
        self.assertFalse(img_res.used_files_api)
        self.assertEqual(img_res.frames_embedded, 1)

        self.assertEqual(vid_res.mime_type, "video/mp4")
        self.assertEqual(vid_res.embedding, [0.4, 0.5, 0.6])
        self.assertFalse(vid_res.used_files_api)
        self.assertEqual(vid_res.frames_embedded, 1)

        first_call = mock_client.models.embed_content.call_args_list[0].kwargs
        self.assertIsInstance(first_call["contents"], types.Content)
        self.assertEqual(len(first_call["contents"].parts), 1)
        self.assertEqual(
            first_call["contents"].parts[0].inline_data.mime_type,
            "image/png",
        )
        self.assertEqual(first_call["config"].task_type, "RETRIEVAL_DOCUMENT")
        self.assertEqual(first_call["config"].output_dimensionality, 256)
        mock_client.files.upload.assert_not_called()

    def test_embed_file_files_api_large_file_force_flag_and_cleanup_on_error(self) -> None:
        mock_client = MagicMock()
        processing_file = types.File(
            name="files/vid-1",
            uri="https://example.invalid/files/vid-1",
            mime_type="video/mp4",
            state=types.FileState.PROCESSING,
        )
        active_file = types.File(
            name="files/vid-1",
            uri="https://example.invalid/files/vid-1",
            mime_type="video/mp4",
            state=types.FileState.ACTIVE,
        )
        active_img = types.File(
            name="files/img-2",
            uri="https://example.invalid/files/img-2",
            mime_type="image/jpeg",
            state=types.FileState.ACTIVE,
        )
        mock_client.files.upload.side_effect = [processing_file, active_img]
        mock_client.files.get.return_value = active_file
        mock_client.models.embed_content.side_effect = [
            _make_embed_response([[1.0, 2.0]]),
            genai_errors.ServerError(500, {"error": {"message": "server down"}}),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            large_video = root / "video tiếng việt lớn.mp4"
            large_video.write_bytes(b"0" * 512)
            forced_jpg = root / "small.jpg"
            forced_jpg.write_bytes(b"jpg-bytes")

            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client), patch(
                "src.app.core.ai.service.time.sleep"
            ):
                service = AIService(api_key="AIzaFiles1234", inline_max_bytes=100)
                res = service.embed_file(large_video)

                self.assertTrue(res.used_files_api)
                self.assertEqual(res.embedding, [1.0, 2.0])
                upload_file_arg = mock_client.files.upload.call_args_list[0].kwargs["file"]
                self.assertIsInstance(upload_file_arg, io.IOBase)
                self.assertNotIsInstance(upload_file_arg, Path)
                mock_client.files.get.assert_called_once_with(name="files/vid-1")
                mock_client.files.delete.assert_any_call(name="files/vid-1")

                # force_files_api=True dù file nhỏ hơn inline_max_bytes và phải cleanup khi embed lỗi
                with self.assertRaises(AIServiceError):
                    service.embed_file(forced_jpg, force_files_api=True)
                mock_client.files.delete.assert_any_call(name="files/img-2")

    def test_embed_file_error_cases(self) -> None:
        mock_client = MagicMock()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_file = root / "empty.png"
            empty_file.write_bytes(b"")
            txt_file = root / "note.txt"
            txt_file.write_text("hello", encoding="utf-8")
            valid_vid = root / "clip.mp4"
            valid_vid.write_bytes(b"video-content-exceeding-limit")

            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaError1234", inline_max_bytes=5)

                with self.assertRaises(AIServiceError):
                    service.embed_file(root / "missing.png")
                with self.assertRaises(AIServiceError):
                    service.embed_file(empty_file)
                with self.assertRaises(AIServiceError):
                    service.embed_file(txt_file)

                # FileState.FAILED phải dọn file upload và ném AIServiceError
                mock_client.files.upload.return_value = types.File(
                    name="files/failed-1",
                    uri="https://example.invalid/files/failed-1",
                    mime_type="video/mp4",
                    state=types.FileState.FAILED,
                )
                with self.assertRaises(AIServiceError):
                    service.embed_file(valid_vid)
                mock_client.files.delete.assert_called_with(name="files/failed-1")

                # Timeout polling trên Files API
                mock_client.files.upload.return_value = types.File(
                    name="files/slow-1",
                    uri="https://example.invalid/files/slow-1",
                    mime_type="video/mp4",
                    state=types.FileState.PROCESSING,
                )
                with patch(
                    "src.app.core.ai.service.time.monotonic",
                    side_effect=[0.0, 200.0],
                ):
                    with self.assertRaises(AIServiceError):
                        service.embed_file(valid_vid)
                mock_client.files.delete.assert_called_with(name="files/slow-1")

    def test_embed_file_static_gif(self) -> None:
        mock_client = MagicMock()
        mock_client.models.embed_content.return_value = _make_embed_response(
            [[0.11, 0.22]]
        )

        with tempfile.TemporaryDirectory() as tmp:
            gif_path = _create_gif(Path(tmp) / "static.gif", [(255, 0, 0)])
            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaGifStatic1234")
                res = service.embed_file(gif_path)

        self.assertEqual(res.mime_type, "image/gif")
        self.assertEqual(res.frames_embedded, 1)
        self.assertFalse(res.used_files_api)
        sent_content = mock_client.models.embed_content.call_args.kwargs["contents"]
        self.assertIsInstance(sent_content, types.Content)
        self.assertEqual(len(sent_content.parts), 1)
        self.assertEqual(sent_content.parts[0].inline_data.mime_type, "image/png")

    def test_embed_file_animated_gif_sampling_and_corrupted_gif(self) -> None:
        mock_client = MagicMock()
        mock_client.models.embed_content.return_value = _make_embed_response(
            [[0.9, 0.8, 0.7]]
        )
        distinct_colors = [(i * 25, 40, 200 - i * 15) for i in range(10)]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            anim_gif = _create_gif(root / "animated 10f.gif", distinct_colors)
            bad_gif = root / "corrupted.gif"
            bad_gif.write_bytes(b"GIF89a-not-actually-a-valid-gif")

            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaGifAnim1234", max_gif_frames=6)
                res = service.embed_file(anim_gif)

                with self.assertRaises(AIServiceError):
                    service.embed_file(bad_gif)

        self.assertEqual(res.mime_type, "image/gif")
        self.assertEqual(res.frames_embedded, 6)
        self.assertFalse(res.used_files_api)

        sent_content = mock_client.models.embed_content.call_args.kwargs["contents"]
        self.assertIsInstance(sent_content, types.Content)
        self.assertEqual(len(sent_content.parts), 6)
        for part in sent_content.parts:
            self.assertEqual(part.inline_data.mime_type, "image/png")

        # Kiểm tra frame đầu tiên (0) và cuối cùng (9) được giữ lại khi lấy mẫu
        first_img = Image.open(io.BytesIO(sent_content.parts[0].inline_data.data))
        last_img = Image.open(io.BytesIO(sent_content.parts[-1].inline_data.data))
        self.assertEqual(first_img.getpixel((0, 0))[:3], distinct_colors[0])
        self.assertEqual(last_img.getpixel((0, 0))[:3], distinct_colors[-1])

    def test_embed_file_oversized_gif_uses_files_api_and_cleans_up(self) -> None:
        mock_client = MagicMock()
        mock_client.files.upload.side_effect = [
            types.File(
                name="files/gif-f1",
                uri="https://example.invalid/files/gif-f1",
                mime_type="image/png",
                state=types.FileState.ACTIVE,
            ),
            types.File(
                name="files/gif-f2",
                uri="https://example.invalid/files/gif-f2",
                mime_type="image/png",
                state=types.FileState.ACTIVE,
            ),
        ]
        mock_client.models.embed_content.return_value = _make_embed_response([[0.5, 0.5]])

        with tempfile.TemporaryDirectory() as tmp:
            gif_path = _create_gif(
                Path(tmp) / "big_gif.gif",
                [(10, 20, 30), (200, 100, 50)],
            )
            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                # Ngưỡng inline_max_bytes rất nhỏ để ép GIF chuyển sang upload từng PNG frame
                service = AIService(api_key="AIzaGifBig1234", inline_max_bytes=10)
                res = service.embed_file(gif_path)

        self.assertTrue(res.used_files_api)
        self.assertEqual(res.frames_embedded, 2)
        self.assertEqual(mock_client.files.upload.call_count, 2)
        for call in mock_client.files.upload.call_args_list:
            self.assertIsInstance(call.kwargs["file"], io.BytesIO)
            self.assertEqual(call.kwargs["config"].mime_type, "image/png")
        mock_client.files.delete.assert_any_call(name="files/gif-f1")
        mock_client.files.delete.assert_any_call(name="files/gif-f2")

    def test_embed_batch_sync_mixed_media_and_chunking(self) -> None:
        mock_client = MagicMock()
        mock_client.models.embed_content.side_effect = [
            _make_embed_response([[1.0], [2.0]]),
            _make_embed_response([[3.0]]),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            png_path = root / "1.png"
            gif_path = _create_gif(
                root / "2.gif",
                [(10, 10, 10), (40, 40, 40), (80, 80, 80), (120, 120, 120)],
            )
            mp4_path = root / "3.mp4"
            png_path.write_bytes(b"small-png")
            mp4_path.write_bytes(b"small-mp4")

            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaBatch1234")
                result = service.embed_batch(
                    [png_path, gif_path, mp4_path],
                    batch_size=2,
                )

            self.assertIsInstance(result, BatchEmbeddingResult)
            self.assertEqual(result.success_count, 3)
            self.assertEqual(result.failure_count, 0)
            self.assertFalse(result.has_failures)
            self.assertEqual(result.embeddings_by_path[png_path], [1.0])
            self.assertEqual(result.embeddings_by_path[gif_path], [2.0])
            self.assertEqual(result.embeddings_by_path[mp4_path], [3.0])

            chunk_1_contents = mock_client.models.embed_content.call_args_list[0].kwargs[
                "contents"
            ]
            self.assertEqual(len(chunk_1_contents), 2)
            self.assertIsInstance(chunk_1_contents[0], types.Content)
            self.assertEqual(len(chunk_1_contents[0].parts), 1)
            self.assertEqual(len(chunk_1_contents[1].parts), 4)

            chunk_2_contents = mock_client.models.embed_content.call_args_list[1].kwargs[
                "contents"
            ]
            self.assertEqual(len(chunk_2_contents), 1)

            # Kiểm tra chia chunk theo max_inline_batch_bytes (tính cả PNG bytes sau giải mã GIF)
            mock_client.models.embed_content.reset_mock()
            mock_client.models.embed_content.side_effect = [
                _make_embed_response([[1.1]]),
                _make_embed_response([[2.2]]),
            ]
            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaBatch1234")
                byte_chunked = service.embed_batch(
                    [png_path, gif_path],
                    batch_size=10,
                    max_inline_batch_bytes=50,
                )
            self.assertEqual(byte_chunked.success_count, 2)
            self.assertEqual(mock_client.models.embed_content.call_count, 2)

    def test_embed_batch_sync_hybrid_cleanup_and_error_isolation(self) -> None:
        mock_client = MagicMock()
        mock_client.files.upload.return_value = types.File(
            name="files/batch-vid",
            uri="https://example.invalid/files/batch-vid",
            mime_type="video/mp4",
            state=types.FileState.ACTIVE,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid_png = root / "ok.png"
            valid_png.write_bytes(b"ok-png")
            large_vid = root / "big.mp4"
            large_vid.write_bytes(b"v" * 200)
            bad_gif = root / "broken.gif"
            bad_gif.write_bytes(b"not-a-gif")
            missing_file = root / "missing.jpg"

            # Trường hợp 1: lỗi validation + GIF hỏng không chặn file hợp lệ & file upload vẫn được xóa
            mock_client.models.embed_content.return_value = _make_embed_response(
                [[1.0], [2.0]]
            )
            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaIso1234", inline_max_bytes=50)
                res1 = service.embed_batch([missing_file, bad_gif, valid_png, large_vid])

            self.assertEqual(res1.success_count, 2)
            self.assertEqual(res1.failure_count, 2)
            self.assertEqual(
                {f.file_path for f in res1.failed},
                {missing_file, bad_gif},
            )
            mock_client.files.delete.assert_called_once_with(name="files/batch-vid")

            # Trường hợp 2: lỗi 400 ở mức chunk tự fallback nhúng lẻ từng file để cứu valid_png
            mock_client.models.embed_content.reset_mock()
            mock_client.files.delete.reset_mock()
            mock_client.models.embed_content.side_effect = [
                genai_errors.ClientError(400, {"error": {"message": "bad item"}}),
                _make_embed_response([[9.9]]),
                genai_errors.ClientError(400, {"error": {"message": "video invalid"}}),
            ]
            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaIso1234", inline_max_bytes=50)
                res2 = service.embed_batch([valid_png, large_vid])

            self.assertEqual(res2.success_count, 1)
            self.assertEqual(res2.succeeded[0].file_path, valid_png)
            self.assertEqual(res2.failure_count, 1)
            self.assertEqual(res2.failed[0].file_path, large_vid)
            mock_client.files.delete.assert_called_once_with(name="files/batch-vid")

            # Trường hợp 3: lỗi xác thực 401 KHÔNG fallback từng file
            mock_client.models.embed_content.reset_mock()
            mock_client.models.embed_content.side_effect = genai_errors.ClientError(
                401, {"error": {"message": "invalid key"}}
            )
            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaIso1234", inline_max_bytes=500)
                res3 = service.embed_batch([valid_png, large_vid])

            self.assertEqual(res3.success_count, 0)
            self.assertEqual(res3.failure_count, 2)
            self.assertEqual(mock_client.models.embed_content.call_count, 1)

    def test_embed_batch_async_no_wait_keeps_uploaded_files(self) -> None:
        mock_client = MagicMock()
        mock_client.files.upload.return_value = types.File(
            name="files/async-vid-1",
            uri="https://example.invalid/files/async-vid-1",
            mime_type="video/mp4",
            state=types.FileState.ACTIVE,
        )
        created_job = types.BatchJob(
            name="batches/job-123",
            state=types.JobState.JOB_STATE_PENDING,
        )
        mock_client.batches.create_embeddings.return_value = created_job

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img_path = root / "meme.png"
            vid_path = root / "clip.mp4"
            img_path.write_bytes(b"tiny-png")
            vid_path.write_bytes(b"v" * 200)

            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client):
                service = AIService(api_key="AIzaAsync1234", inline_max_bytes=50)
                res = service.embed_batch(
                    [img_path, vid_path],
                    use_batch_api=True,
                    wait_for_batch=False,
                    display_name="meme-batch-job",
                    output_dimensionality=512,
                )

        self.assertIs(res.batch_job, created_job)
        self.assertEqual(res.uploaded_file_names, ("files/async-vid-1",))
        self.assertEqual(res.success_count, 0)
        self.assertEqual(res.failure_count, 0)
        mock_client.files.delete.assert_not_called()

        create_kwargs = mock_client.batches.create_embeddings.call_args.kwargs
        self.assertEqual(create_kwargs["model"], DEFAULT_EMBEDDING_MODEL)
        self.assertIsInstance(create_kwargs["src"], types.EmbeddingsBatchJobSource)
        inlined = create_kwargs["src"].inlined_requests
        self.assertIsInstance(inlined, types.EmbedContentBatch)
        self.assertEqual(len(inlined.contents), 2)
        self.assertEqual(inlined.config.output_dimensionality, 512)
        self.assertEqual(create_kwargs["config"].display_name, "meme-batch-job")

    def test_embed_batch_async_wait_for_batch_polls_parses_and_cleans_up(self) -> None:
        mock_client = MagicMock()
        mock_client.files.upload.return_value = types.File(
            name="files/async-vid-2",
            uri="https://example.invalid/files/async-vid-2",
            mime_type="video/mp4",
            state=types.FileState.ACTIVE,
        )
        mock_client.batches.create_embeddings.return_value = types.BatchJob(
            name="batches/job-456",
            state=types.JobState.JOB_STATE_QUEUED,
        )
        running_job = types.BatchJob(
            name="batches/job-456",
            state=types.JobState.JOB_STATE_RUNNING,
        )
        succeeded_job = types.BatchJob(
            name="batches/job-456",
            state=types.JobState.JOB_STATE_PARTIALLY_SUCCEEDED,
            dest=types.BatchJobDestination(
                inlined_embed_content_responses=[
                    types.InlinedEmbedContentResponse(
                        response=types.SingleEmbedContentResponse(
                            embedding=types.ContentEmbedding(values=[0.3, 0.4])
                        )
                    ),
                    types.InlinedEmbedContentResponse(
                        error=types.JobError(message="video too long")
                    ),
                ]
            ),
        )
        mock_client.batches.get.side_effect = [running_job, succeeded_job]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gif_path = _create_gif(root / "anim.gif", [(1, 2, 3), (4, 5, 6)])
            vid_path = root / "long.mp4"
            vid_path.write_bytes(b"v" * 2000)

            with patch("src.app.core.ai.service.genai.Client", return_value=mock_client), patch(
                "src.app.core.ai.service.time.sleep"
            ):
                service = AIService(api_key="AIzaAsyncWait1234", inline_max_bytes=1000)
                res = service.embed_batch(
                    [gif_path, vid_path],
                    use_batch_api=True,
                    wait_for_batch=True,
                    poll_interval=0.1,
                )

        self.assertIs(res.batch_job, succeeded_job)
        self.assertEqual(res.success_count, 1)
        self.assertEqual(res.succeeded[0].file_path, gif_path)
        self.assertEqual(res.succeeded[0].frames_embedded, 2)
        self.assertEqual(res.succeeded[0].embedding, [0.3, 0.4])
        self.assertEqual(res.failure_count, 1)
        self.assertEqual(res.failed[0].file_path, vid_path)
        self.assertIn("video too long", res.failed[0].error)
        self.assertEqual(res.uploaded_file_names, ())
        mock_client.files.delete.assert_called_once_with(name="files/async-vid-2")


if __name__ == "__main__":
    unittest.main()
