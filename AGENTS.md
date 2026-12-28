# AGENTS.md — Hướng dẫn & Quy định dự án ToolMeme

Tài liệu này định nghĩa bối cảnh, kiến trúc, yêu cầu nghiệp vụ và các quy tắc bắt buộc dành cho AI Agent (Antigravity) khi tham gia phát triển, bảo trì dự án **ToolMeme**.

---

## 1. Tổng Quan Dự Án & Yêu Cầu Cốt Lõi

### 1.1. Mục tiêu chức năng
- Tìm kiếm ảnh cục bộ nhanh bằng truy vấn ngôn ngữ tự nhiên (tiếng Việt/tiếng Anh) nhờ mô hình nhúng đa phương thức (đưa cả ảnh và văn bản vào cùng không gian vector).
- Quản lý thư mục ảnh cục bộ: thêm ảnh mới, tự động chuẩn hóa/đổi mã ảnh, sinh thumbnail, tính vector nhúng và đồng bộ cơ sở dữ liệu nền.
- Xem trước kết quả dạng lưới (thumbnail grid), mở file/thư mục gốc, sao chép đường dẫn/ảnh và quản lý cấu hình trực tiếp trên giao diện.

### 1.2. Yêu cầu phi chức năng bắt buộc (Non-Functional Requirements)
1. **Tách biệt tuyệt đối UI và Backend**: Hai phân hệ `ui/` và `backend/` độc lập hoàn toàn về phụ thuộc mã nguồn, chỉ giao tiếp qua hợp đồng DTO (Pydantic v2) và lớp Facade/API chuẩn hóa.
2. **Khởi động nhanh bằng biến môi trường Windows**:
   - Hỗ trợ gọi nhanh từ `Win+R`, Command Prompt hoặc PowerShell thông qua biến môi trường `PATH` và các biến cấu hình `IMGSEARCH_*` của Windows.
   - Giao diện phải hiển thị tức thì (< 1 giây): **tuyệt đối không** load model, kết nối API mạng hay quét thư mục đồng bộ trên Qt Main Thread; sử dụng cơ chế lazy-loading và background workers.
3. **Cấu hình động tại thời điểm chạy (Dynamic Re-configuration)**:
   - Người dùng có thể cập nhật trực tiếp API Key, đường dẫn thư mục ảnh (`IMAGE_DIR`), model nhúng và các tham số tìm kiếm từ giao diện Settings mà không cần sửa code.
   - Khi thay đổi cấu hình, backend phải validate, lưu an toàn và gọi cơ chế xóa cache singleton (`clear_settings_cache()`) để nạp lại client/watcher ngay lập tức.
4. **Thêm ảnh -> Đổi mã ảnh -> Cập nhật DB nhất quán**:
   - Mọi ảnh mới thêm vào hệ thống đều phải được kiểm tra định dạng, kiểm tra trùng lặp bằng `sha256sum`, sinh **mã ảnh chuẩn hóa** (`image_code`), đổi tên file vật lý theo mã ảnh, cập nhật SQLite DB, tạo thumbnail và lập chỉ mục vector vào Vector Store thông qua LangChain.

---

## 2. Tech Stack & Công Cụ Phát Triển

| Thành phần | Công nghệ / Thư viện | Vai trò & Quy chuẩn áp dụng |
| :--- | :--- | :--- |
| **Runtime & Packaging** | Python `>= 3.12`, `uv`, `setuptools` | Quản lý dependency bằng `uv.lock`; định nghĩa CLI và GUI entrypoints trong `pyproject.toml` (`[project.scripts]` & `[project.gui-scripts]`). |
| **AI / Embedding & Vector** | **LangChain** (`langchain`, VectorStore) | Chuẩn hóa giao diện `MultimodalEmbeddings` (hỗ trợ nhúng cả ảnh và văn bản) và tích hợp Vector Store cục bộ (SQLite-vec) lưu trên ổ đĩa. |
| **Desktop UI** | **Qt for Python** (`PySide6` ưu tiên, tương thích `PyQt6`) | Giao diện tìm kiếm nhanh, lưới thumbnail ảo hóa, màn hình Settings, quản lý tác vụ nền qua `QThreadPool` / `QRunnable` + Qt Signals/Slots. |
| **Metadata Database & ORM** | **SQLite** (WAL mode), **SQLAlchemy 2.0** (`Mapped` / `mapped_column`) | Lưu metadata ảnh (`image_code`, tên gốc, đường dẫn hiện tại, `sha256sum`, trạng thái `PROCESSING/READY/FAILED`, kích thước, timestamps). |
| **Validation & Config** | **Pydantic v2**, `pydantic-settings` | DTO Request/Response (`extra="forbid"` cho request, `from_attributes=True` cho response) và quản lý cấu hình từ Windows Env + file config người dùng. |
| **Image Processing** | **Pillow (`PIL`)** | Validate file ảnh, đọc kích thước, chuẩn hóa định dạng đầu vào cho model và sinh thumbnail cục bộ lưu cache. |
| **Background & Watcher** | `concurrent.futures.ThreadPoolExecutor`, `queue.Queue`, `watchdog` | Thay thế Celery/Redis cho môi trường desktop cục bộ: hàng đợi xử lý nhúng ảnh nền và theo dõi thay đổi trong `IMAGE_DIR`. |
| **CLI, Testing & Lint** | `Typer`, `pytest`, `pytest-cov`, `ruff` | CLI quản trị DB/Index (`cli db`, `cli index`, `cli env`), kiểm thử tự động có Factory và lint/format bằng `ruff`. |

---

## 3. Kiến Trúc Tổng Thể & Ranh Giới Tách Biệt UI / Backend

### 3.1. Sơ đồ kiến trúc phân tầng

```mermaid
flowchart TB
    subgraph UI["Tầng Giao Diện (ui/ - Qt for Python)"]
        direction TB
        Views["Views & Widgets (SearchWindow, SettingsDialog, ImageGrid)"]
        VM["ViewModels / Presenters (Qt Signals & Slots)"]
        QtWorker["Qt Async Bridge (QThreadPool / QRunnable)"]
        Client["BackendClient (Giao tiếp duy nhất qua DTO)"]

        Views --> VM
        VM --> QtWorker
        QtWorker --> Client
    end

    subgraph Backend["Tầng Backend (backend/app/ - Thuần Python, KHÔNG import Qt)"]
        direction TB
        API["API / Facade Layer (app/api/: ImageAPI, SearchAPI, ConfigAPI)"]
        SC["Schemas (app/schemas/: Pydantic v2 Request/Response DTO)"]
        SV["Services (app/services/: SearchService, ImageService, ConfigService, SyncService)"]
        CR["CRUD Layer (app/crud/: CRUDBase & ImageCRUD)"]
        MD["ORM Models (app/models/: SQLAlchemy 2.0)"]
        Core["Core & Dependencies (Settings, ErrorCode, AppException, APIResponse, DI Cache)"]

        API --> SC
        API --> SV
        SV --> CR
        CR --> MD
        SV --> Core
    end

    subgraph Background["Xử Lý Nền Cục Bộ (backend/app/workers/)"]
        WQ["Ingestion Worker Pool (Thumbnail + LangChain Embed + Vector Upsert)"]
        FW["Folder Watcher (watchdog theo dõi IMAGE_DIR)"]
    end

    subgraph Storage["Lưu Trữ & AI Cục Bộ / API"]
        SQLite[("SQLite WAL (Metadata & Sync State)")]
        VectorDB[("LangChain VectorStore (Chroma / FAISS Local)")]
        Disk[("IMAGE_DIR & Thumbnail Cache")]
        EmbedModel["LangChain Multimodal Embedding Model"]
    end

    Client -->|"Pydantic Request -> APIResponse"| API
    CR --> SQLite
    SV --> VectorDB
    SV --> Disk
    SV -->|"enqueue(image_id)"| WQ
    FW -->|"on_created / on_deleted"| SV
    WQ --> EmbedModel
    WQ --> VectorDB
    WQ --> Disk
    WQ --> SQLite
```

### 3.2. Cấu trúc thư mục chuẩn

```text
project-root/
├── AGENTS.md
├── pyproject.toml                  # Khai báo uv, ruff, pytest, gui-scripts, cli scripts
├── backend/
│   ├── app/
│   │   ├── main.py                 # Bootstrap backend, lifespan/init DB, clear_settings_cache()
│   │   ├── core/
│   │   │   ├── config.py           # Settings(BaseSettings), Windows Env + config file, SecretStr
│   │   │   ├── error_code.py       # ErrorCode(Enum): mã lỗi nghiệp vụ & status code
│   │   │   ├── exception.py        # AppException & bộ chuyển đổi exception -> APIResponse.error
│   │   │   ├── response.py         # APIResponse (.ok, .paginate, .error)
│   │   │   ├── request.py          # PaginationQuery (model_dump(exclude_none=True))
│   │   │   └── logging.py          # setup_logging() (console màu dev / JSON file prod)
│   │   ├── dependencies/
│   │   │   ├── database.py         # get_db_engine() (@lru_cache) & get_db_session() (UoW)
│   │   │   ├── embedding.py        # get_embedding_client() (@lru_cache) qua LangChain
│   │   │   ├── vector_store.py     # get_vector_store() (@lru_cache) qua LangChain
│   │   │   └── worker_pool.py      # get_task_queue() / ThreadPoolExecutor quản lý tác vụ nền
│   │   ├── api/                    # Thin Controller / Facade (tương đương routes/ trong backend.md)
│   │   │   ├── search_api.py       # Tìm kiếm ảnh bằng ngôn ngữ tự nhiên & lọc metadata
│   │   │   ├── image_api.py        # Thêm ảnh, đổi mã ảnh, xóa, retry index, đồng bộ thư mục
│   │   │   └── config_api.py       # Đọc/cập nhật API key, IMAGE_DIR, model & hot-reload
│   │   ├── schemas/                # Pydantic v2 DTOs (SearchSchema, ImageSchema, ConfigSchema)
│   │   ├── ai/                     # bọc, overwrite lại các thành phần chứa Langchain, phục vụ logic của service   
│   │   ├── services/               # Business Logic (SearchService, ImageService, ConfigService, SyncService)
│   │   ├── crud/                   # CRUDBase + CRUDImage + CRUDConfigHistory
│   │   ├── models/                 # SQLAlchemy 2.0 ORM Models + Enums (ImageStatus)
│   │   ├── workers/                # Background tasks (process_image_task, sync_folder_task, watcher)
│   │   └── utils/                  # file_utils.py (sha256, rename, thumbnail), code_generator.py
│   └── scripts/                    # Typer CLI: db create/drop/inspect, index rebuild, env setup
├── ui/
│   ├── main.py                     # Entrypoint GUI khởi động nhanh (QApplication)
│   ├── client/                     # BackendClient & EventBridge (chuyển callback nền -> Qt Signal)
│   ├── workers/                    # QRunnable / QThread wrappers gọi BackendClient không block UI
│   ├── viewmodels/                 # State management cho Search, Gallery, Settings
│   ├── views/                      # MainWindow, SettingsDialog, ImagePreviewDialog
│   └── widgets/                    # SearchBar, ThumbnailGrid, StatusToast, DropZone
└── tests/
    ├── conftest.py                 # Env test riêng, temp SQLite, temp VectorStore, mock Embeddings
    ├── backend/                    # Unit & Integration tests cho API, Services, CRUD, Workers
    └── ui/                         # pytest-qt tests (mock BackendClient)
```

### 3.3. Luật phụ thuộc cứng (Dependency Rules)
Agent **BẮT BUỘC** tuân thủ các quy tắc biên giới sau khi viết hoặc refactor mã nguồn:
1. **Luồng phụ thuộc một chiều trong Backend**: `api` -> `schemas` / `services` -> `crud` -> `models`, dựa trên `core` và `dependencies`. Không bao giờ gọi ngược từ `crud`/`models` lên `services` hoặc `api`.
2. **Backend mù về UI**: Không một file nào trong `backend/` được phép `import PySide6`, `import PyQt6` hay `from ui...`. Để thông báo tiến độ background task ra ngoài (ví dụ cập nhật progress bar khi index ảnh), Backend chỉ nhận callback/observer thuần Python hoặc phát event qua hàng đợi trừu tượng.
3. **UI mù về hạ tầng dữ liệu**: Không một file nào trong `ui/` được phép import `sqlalchemy`, `langchain`, `chromadb`, `faiss`, `app.models`, `app.crud` hoặc tự ý đổi tên/xóa file ảnh trong `IMAGE_DIR`. Mọi thao tác phải đi qua `ui/client/` -> `backend/app/api/`.
4. **Chuẩn hóa phản hồi**: Mọi phương thức ở tầng `backend/app/api/` phải bắt exception tập trung và trả về `APIResponse` (`.ok()`, `.paginate()`, `.error(error_code, message)`) tương tự `backend.md`, giúp UI xử lý thành công/lỗi đồng nhất.

---

## 4. Chi Tiết Thiết Kế Từng Tầng Backend (Kế Thừa từ `backend.md`)

### 4.1. Core Foundation (`backend/app/core/`)
- **`config.py` (`Settings(BaseSettings)`)**:
  - Đọc cấu hình từ biến môi trường hệ điều hành Windows (`env_prefix="IMGSEARCH_"`) kết hợp file cấu hình người dùng cục bộ (`%APPDATA%\ImgSearch\config.env` hoặc đường dẫn trỏ bởi `IMGSEARCH_CONFIG_FILE`).
  - Các trường nhạy cảm như `API_KEY` **phải** khai báo bằng `pydantic.SecretStr`, tuyệt đối không in ra log hoặc trả plaintext về UI (chỉ trả dạng masked như `sk-...1234` khi hiển thị Settings).
  - Các đường dẫn (`IMAGE_DIR`, `DATA_DIR`, `THUMBNAIL_DIR`, `VECTOR_DB_DIR`) chuẩn hóa bằng `pathlib.Path` và tự động tạo thư mục con dữ liệu khi khởi động nếu chưa tồn tại.
  - Bắt buộc duy trì hàm `clear_settings_cache()` để xóa `@lru_cache` của toàn bộ provider (`get_settings`, `get_db_engine`, `get_embedding_client`, `get_vector_store`, `get_folder_watcher`) phục vụ cả **runtime config reload** và **test isolation**.
- **`error_code.py` & `exception.py`**:
  - Định nghĩa `ErrorCode(enum.Enum)` kèm mã lỗi tường minh: `UNKNOWN_ERROR`, `VALIDATION_ERROR`, `CONFIG_INVALID`, `API_KEY_MISSING`, `IMAGE_DIR_NOT_FOUND`, `UNSUPPORTED_IMAGE_TYPE`, `IMAGE_TOO_LARGE`, `IMAGE_ALREADY_EXISTS`, `IMAGE_NOT_FOUND`, `FILE_RENAME_FAILED`, `EMBEDDING_FAILED`, `VECTOR_STORE_ERROR`, `DATA_INTEGRITY_ERROR`.
  - Mọi lỗi nghiệp vụ ném `AppException(error_code=..., message=...)` và được tầng `api/` chuyển thành `APIResponse.error(...)`.
- **`logging.py`**:
  - Chế độ `dev`: log có màu ra console ở mức `DEBUG`.
  - Chế độ `prod`: log JSON có cấu trúc ra rotating file trong `DATA_DIR/logs/` ở mức `INFO` (che giấu/không ghi `SecretStr`).

### 4.2. Dependencies & Unit-of-Work (`backend/app/dependencies/`)
- **`database.py`**:
  - SQLite chạy ở chế độ `PRAGMA journal_mode=WAL;` và `PRAGMA foreign_keys=ON;` để đọc/ghi đồng thời giữa UI search và background worker không bị khóa (`database is locked`).
  - Duy trì mô hình **Unit-of-Work / Transaction-per-operation**: context manager `get_db_session()` mở một `Session`, tự động `commit()` khi khối xử lý thành công và `rollback()` ngay lập tức nếu có ngoại lệ.
- **`embedding.py` & `vector_store.py` (LangChain)**:
  - Đóng gói model nhúng đa phương thức (hỗ trợ cả `embed_query(text: str)` và `embed_image(image_path: Path)` / `embed_images(paths: list[Path])`) sau một interface thống nhất kế thừa `langchain_core.embeddings.Embeddings` (mở rộng thêm phương thức nhúng ảnh).
  - Khởi tạo **lazy** (chỉ tải/kết nối lần đầu khi có yêu cầu search hoặc index, hoặc khởi tạo trong background thread sau khi UI đã hiện).
  - Lưu trữ metadata vector gồm `image_code`, `image_id`, `file_ext`, `indexed_at` để ánh xạ 1-1 với bảng `images` trong SQLite.

### 4.3. CRUD & ORM Models (`backend/app/crud/`, `backend/app/models/`)
- **`CRUDBase[ModelType, CreateSchemaType, UpdateSchemaType]`**:
  - Kế thừa nguyên mẫu từ `backend.md`: `_save(db_obj, auto_flush=True, auto_commit=False)`, `get(ident, on_not_found=...)`, `get_multi(...)` (đếm `total_count` trước, trả `([], 0)` ngay nếu rỗng), `create()`, `update()` (dùng `model_dump(exclude_unset=True)`), `delete()`.
- **Bảng dữ liệu chính (`images`)**:
  - `id`: Khóa chính tăng tự động hoặc UUID.
  - `image_code`: `String`, `unique=True`, `index=True` — mã ảnh chuẩn hóa (đồng bộ với tên file và ID trong Vector Store).
  - `original_filename`: Tên file gốc trước khi đổi mã.
  - `current_filename`: Tên file hiện tại sau khi đổi mã (ví dụ `IMG_20261228_A1B2C3.jpg`).
  - `file_path`: Đường dẫn tương đối so với `IMAGE_DIR` (tránh hỏng DB khi người dùng di chuyển thư mục gốc).
  - `thumbnail_path`: Đường dẫn tương đối tới ảnh thumbnail cache.
  - `sha256sum`: `String(64)`, `unique=True`, `index=True` — chống thêm ảnh trùng nội dung.
  - `width`, `height`, `file_size`, `file_ext`: Metadata kỹ thuật của ảnh.
  - `status`: Enum `ImageStatus` (`PROCESSING`, `READY`, `FAILED`, `DELETED`).
  - `error_message`: `Text | None` — lưu lý do lỗi nếu `status == FAILED` để hiển thị trên UI và cho phép retry.
  - `created_at`, `updated_at`, `indexed_at`: Timestamps UTC.
- Khi import `backend/app/models/__init__.py`, luôn gọi `configure_mappers()` để phát hiện sớm lỗi ánh xạ ORM.

---

## 5. Các Luồng Nghiệp Vụ Trọng Tâm (End-to-End Flows)

### 5.1. Luồng Khởi Động Nhanh Trên Windows (Fast Startup)

1. Người dùng cài đặt/chạy script thiết lập biến môi trường Windows (`cli env setup` hoặc `scripts/install_win_env.ps1`):
   - Thêm thư mục chứa executable/venv Scripts vào User `PATH`.
   - Thiết lập các biến mặc định nếu cần: `IMGSEARCH_HOME`, `IMGSEARCH_IMAGE_DIR`, `IMGSEARCH_API_KEY`, `IMGSEARCH_CONFIG_FILE`.
2. Khi người dùng mở app (qua `Win+R` -> `imgsearch` hoặc terminal):
   - `ui/main.py` khởi tạo `QApplication` và hiển thị `SearchWindow` ngay lập tức (không import LangChain/torch/vector libs ở top-level của `ui/`).
   - Sau sự kiện `show()`, `MainWindow` đẩy 1 `StartupWorker(QRunnable)` vào `QThreadPool` để gọi `backend.bootstrap()`:
     - Khởi tạo SQLite schema & kiểm tra `IMAGE_DIR`.
     - Lazy-warm LangChain embedding client & Vector Store.
     - Quét nhanh chênh lệch thư mục (delta sync) và bật `FolderWatcher` ở nền.
   - UI hiển thị trạng thái sẵn sàng (ví dụ badge "Đang đồng bộ..." -> "Sẵn sàng - N ảnh") qua Qt Signal mà không bị treo.

### 5.2. Luồng Thêm Ảnh -> Đổi Mã Ảnh -> Cập Nhật DB

**bổ sung sau**

### 5.3. Luồng Tìm Kiếm Ảnh Bằng Ngôn Ngữ Tự Nhiên

**bổ sung sau**

### 5.4. Luồng Cấu Hình Động & Hot-Reload (`ConfigService`)

**bổ sung sau**

---

## 6. Guardrails & Anti-Patterns (Bài Học Từ `backend.md`)

AI Coding Agent **PHẢI** kiểm tra và tránh tuyệt đối các lỗi kỹ thuật đã từng ghi nhận trong phân tích `backend.md`:

| Hạng mục | Anti-Pattern (CẤM) | Quy chuẩn bắt buộc (PHẢI LÀM) |
| :--- | :--- | :--- |
| **SQLAlchemy Null Check** | `Image.indexed_at is not None` trong `.where(...)` (so sánh identity Python, luôn `True`) | Dùng `Image.indexed_at.is_not(None)` hoặc `Image.deleted_at.is_(None)`. |
| **Partial Update (PATCH)** | `if payload.tags:` hoặc `if payload.note:` (không cho phép xóa trắng về `""` hoặc `[]`) | Kiểm tra rõ `if payload.note is not None:` hoặc dựa trên `model_dump(exclude_unset=True)`. |
| **Xóa dữ liệu đa tầng** | Chỉ xóa row trong SQLite mà quên xóa Vector Store & Thumbnail | Luôn xóa đồng bộ Vector DB + Thumbnail + SQLite; dùng `ON DELETE CASCADE` cho bảng phụ. |
| **Trạng thái tác vụ nền** | Để bản ghi kẹt vĩnh viễn ở `PROCESSING` khi API nhúng lỗi | Bắt exception trong worker, có cơ chế retry (backoff), nếu vẫn lỗi thì đặt `status = FAILED` + `error_message`. |
| **Ghép phần mở rộng file** | `f"{code}.{ext}"` khi `ext` đã chứa dấu `.` (gây ra `IMG_01..jpg`) | Chuẩn hóa `ext = Path(name).suffix.lower()` và ghép `f"{code}{ext}"`. |
| **Sinh mã ngẫu nhiên** | Dùng `random.choices` cho mã định danh / token | Dùng module `secrets` (`secrets.token_hex`, `secrets.choice`). |
| **Bảo mật & Log** | Log toàn bộ `Settings` hoặc trả debug dict trong trường `message` | Dùng `SecretStr` cho API Key; không trả dữ liệu debug trong `APIResponse.message`. |
| **Chặn Qt Main Thread** | Gọi `SearchService`, `ImageService`, `Pillow`, hay `LangChain` trực tiếp trong Qt slot | Mọi lệnh gọi `BackendClient` có I/O hoặc AI phải chạy trong `QRunnable`/`QThread`. |
| **Mã giả / Stub** | Để lại hàm `pass` chưa cài đặt trong lớp CRUD/Service | Không để hàm stub không có `NotImplementedError` hoặc chưa hoàn thiện khi bàn giao. |

---

## 7. Quy Chuẩn Kiểm Thử, CLI & Lệnh Vận Hành

### 7.1. Lệnh phát triển chuẩn (dùng `uv`)
```bash
# Cài đặt môi trường & dependencies
uv sync --all-extras

# Chạy ứng dụng giao diện Qt (khởi động nhanh)
uv run imgsearch

# Chạy CLI quản trị DB / Index / Biến môi trường Windows
uv run cli db create
uv run cli db inspect
uv run cli index sync
uv run cli env setup --image-dir "D:\MyImages"

# Kiểm tra lint & format mã nguồn
uv run ruff check --fix .
uv run ruff format .

# Chạy toàn bộ bộ kiểm thử
uv run pytest
```

### 7.2. Chiến lược kiểm thử (`tests/`)
- **Cô lập môi trường test**: Fixture `conftest.py` (autouse) ghi đè biến môi trường trỏ về `tmp_path` (SQLite tạm, VectorStore tạm, `IMAGE_DIR` tạm) và gọi `clear_settings_cache()` trước/sau mỗi test.
- **Mock LangChain Embeddings**: Trong unit và integration tests, sử dụng `FakeMultimodalEmbeddings` (trả về vector xác định theo hash nội dung/tên) để test chạy nhanh, ổn định và không tốn chi phí API thật.
- **Eager Worker Mode trong Test**: Tương tự `task_always_eager=True` của Celery trong `backend.md`, `worker_pool` phải hỗ trợ cờ cấu hình `SYNC_WORKER_MODE=True` khi chạy `pytest` để `process_image_task` thực thi đồng bộ ngay trong test case.
- **Test UI độc lập**: Dùng `pytest-qt` (`qtbot`) kiểm thử tương tác của `ui/` với `MockBackendClient`, đảm bảo kiểm chứng được ranh giới tách biệt UI/Backend.

---

## 8. Checklist Bắt Buộc Cho AI Agent Trước Khi Kết Thúc Task

Trước khi báo hoàn thành một thay đổi mã nguồn, Agent phải tự kiểm tra:
1. **Ranh giới UI / Backend**: `backend/` không import Qt; `ui/` không import SQLAlchemy/LangChain hay thao tác file ảnh trực tiếp.
2. **Không block Main Thread**: Mọi thao tác tìm kiếm, thêm ảnh, đổi mã, đồng bộ thư mục, lưu cấu hình trên UI đều chạy bất đồng bộ qua `QRunnable`/`QThread`.
3. **Đồng bộ 3 nguồn dữ liệu**: Mọi thao tác thêm/đổi mã/xóa ảnh đều giữ nhất quán giữa Filesystem (`IMAGE_DIR` + `THUMBNAIL_DIR`), SQLite DB và LangChain Vector Store.
4. **Cấu hình động**: Nếu thêm trường cấu hình mới vào `Settings`, đã hỗ trợ đọc từ biến môi trường Windows (`IMGSEARCH_*`), cập nhật được qua `ConfigService` và làm mới được qua `clear_settings_cache()`.
5. **Chất lượng & Kiểm thử**: Đã chạy `ruff check`, `ruff format` và `pytest` cho các luồng bị ảnh hưởng; không còn lỗi trong danh sách Anti-Patterns ở Mục 6.
6. **PlanMode**:
    - khi ở PlanMode, thì trước khi artifact được chấp thuận thì chỉ được cập nhật hoặc tạo mới artifact theo yêu cầu.  
    - khi ở PlanMode mà muốn tạo artifact thì tạm thời thoát chế độ, rồi tạo, sau đó quay về PlanMode.
7. **Bảo mật**: tuyệt đối không được đọc file .env muốn đọc format của file .env thì đọc file .env.example  

