# AGENTS.md — Hướng dẫn & Quy định dự án ToolMeme

Tài liệu này định nghĩa bối cảnh, kiến trúc, yêu cầu nghiệp vụ và các quy tắc bắt buộc dành cho AI Agent (Antigravity) khi tham gia phát triển, bảo trì dự án **ToolMeme**.

---

## 1. Tổng quan dự án (Project Overview)
- **Tên dự án:** ToolMeme
- **Mục tiêu:** Ứng dụng Desktop chạy trên Windows giúp quản lý, phân loại, tìm kiếm và thao tác nhanh với kho ảnh meme, tích hợp AI (LangChain) để hỗ trợ gắn thẻ/tìm kiếm thông minh.
- **Hệ điều hành mục tiêu:** Windows 10/11.

---

## 2. Tech Stack & Công cụ
- **Ngôn ngữ:** Python 3.14
- **Giao diện (GUI):** Qt for Python (`PyQt6`).
- **AI Framework:** `LangChain` ,`LangChain Python integrations`.
- **Cơ sở dữ liệu (Database):** SQLite (lưu metadata ảnh, mã ảnh, đường dẫn).
- **Quản lý cấu hình:** file `config.json`.

---

## 3. Yêu cầu cốt lõi & Luồng nghiệp vụ (Core Requirements)

### 3.1. Khởi động nhanh bằng biến môi trường Windows
- Ứng dụng phải hỗ trợ khởi chạy nhanh từ bất kỳ đâu trên Windows (qua `Win + R`, CMD, hoặc PowerShell) thông qua biến môi trường (`PATH` hoặc biến môi trường hệ thống trỏ tới thư mục dự án/script khởi chạy).
- Cung cấp sẵn script hỗ trợ thiết lập (ví dụ: `setup_env.bat` hoặc `install_path.ps1`) và entry point gọn nhẹ (ví dụ: lệnh `toolmeme`).
- Đảm bảo ứng dụng tự động xác định đúng thư mục gốc (`BASE_DIR`) khi được gọi từ bất kỳ Working Directory nào.

### 3.2. Cấu hình động (Dynamic Configuration)
- Cho phép người dùng cấu hình lại các thông số quan trọng trực tiếp trên giao diện (Settings UI) hoặc qua file config mà không cần sửa mã nguồn:
  - **API Key:** (OpenAI, Gemini, v.v. dùng cho LangChain).
  - **Đường dẫn thư mục (Paths):** Thư mục lưu kho ảnh meme, đường dẫn file Database.
- Khi thay đổi cấu hình:
  - Lưu bền vững vào file cấu hình cục bộ (ví dụ: `.env` hoặc `%APPDATA%/ToolMeme/config.json`).
  - Tự động nạp lại (reload) các thành phần liên quan (như LangChain client hoặc đường dẫn quét ảnh) ngay khi lưu hoặc thông báo khởi động lại nếu cần.

### 3.3. Luồng thêm ảnh, đổi mã ảnh & cập nhật Database
Khi người dùng thêm ảnh mới vào ứng dụng (kéo thả, chọn file, hoặc đồng bộ từ thư mục), hệ thống **bắt buộc** thực hiện theo quy trình nhất quán sau:
1. **Tiếp nhận & Kiểm tra:** Xác thực định dạng ảnh hợp lệ (`.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`).
2. **Sinh mã ảnh & Đổi tên (Rename):**
   - Tạo mã ảnh duy nhất (ví dụ: `MEME_0001`, UUID ngắn, hoặc timestamp + hash).
   - Di chuyển/copy ảnh vào thư mục kho ảnh đã cấu hình và đổi tên file theo mã ảnh mới (giữ nguyên phần mở rộng).
3. **Cập nhật Database:**
   - Lưu thông tin ảnh vào DB (mã ảnh, tên gốc, đường dẫn mới, tags, mô tả từ LangChain, ngày tạo).
   - *Lưu ý:* Đảm bảo tính toàn vẹn dữ liệu (Atomic/Transaction). Nếu cập nhật DB thất bại, phải có cơ chế rollback (khôi phục/xóa file vừa copy) để tránh rác dữ liệu.

---

## 4. Cấu trúc thư mục đề xuất (Directory Structure)
Agent cần tuân thủ cấu trúc phân tách rõ ràng giữa UI và Logic:

```text
ToolMeme/
├── AGENTS.md               # File quy định này
├── main.py                 # Entry point khởi chạy ứng dụng
├── requirements.txt        # Danh sách thư viện
├── scripts/                # Script cài đặt biến môi trường Windows (.bat / .ps1)
├── src/
│   ├── app/                # Quản lý cách thành phần backend không phải giao đien
│   │   ├── config/             # Quản lý đọc/ghi config (API key, paths)
│   │   ├── core/               # Quản lý các thành phần cốt lõi 
│   │   │   ├── img_process/    # Logic xử lý file ảnh, đổi mã ảnh, quản lý thư mục
│   │   │   ├── ai/             # Tích hợp LangChain (chains, prompts, embeddings)
│   │   │   ├── db/             # Kết nối DB, models, CRUD operations
│   │   │   └── tool/           # Logic các tool, công cụ chức năng 
│   │   └──app.py              # chứa app chứa tất cả api tính năng 
│   └── ui/                 # Giao diện Qt (MainWindow, SettingsDialog, Widgets)
└── tests/                  # Unit test & Integration test
```

---

## 5. Quy tắc phát triển cho Agent (Agent Guidelines)

### 5.1. Kiến trúc & Hiệu năng (Qt Python)
- **Không làm đơ giao diện (Non-blocking UI):** Mọi tác vụ nặng như gọi API LangChain, xử lý/đổi tên hàng loạt ảnh, hoặc truy vấn DB lớn **bắt buộc** phải chạy trên luồng phụ (`QThread`, `QRunnable` + `QThreadPool`).
- Tách biệt hoàn toàn mã giao diện (`src/ui`) với logic nghiệp vụ (`src/core`, `src/ai`, `src/db`).

### 5.2. Tương thích Windows
- Luôn sử dụng `pathlib.Path` thay vì nối chuỗi thủ công (`os.path` hoặc `/`, `\`) để tránh lỗi đường dẫn trên Windows.
- Xử lý tốt các đường dẫn có khoảng trắng hoặc ký tự tiếng Việt (UTF-8).

### 5.3. Bảo mật & Quản lý lỗi
- **Tuyệt đối không hardcode** API Key hoặc đường dẫn cá nhân vào mã nguồn.
- Không in API Key ra log hoặc console.
- Luôn bắt ngoại lệ (Exception Handling) khi thao tác với File System (file đang bị mở, thiếu quyền ghi) và API mạng (mất kết nối, sai API Key), hiển thị thông báo thân thiện trên giao diện Qt.

### 5.4. Quy chuẩn Code
- Sử dụng Type Hints cho tất cả các hàm và phương thức.
- Viết docstring ngắn gọn cho các module và hàm xử lý nghiệp vụ chính.
### 5.5. Quy tắt làm việc 
- khi ở PlanMode thì trước artifact được chấp thuận thì khi sửa và chấp nhận yêu cầu thì chỉ được cập nhật hoặc tạo mới artifact
- khi ở PlanMode mà muốn tạo artifact thì tạm thời thoát chế độ, rồi tạo, sau đó quay về Plan mode
- tuyệt đối không đọc file .env muốn đọc format của file .env thì đọc file .env.example  

### 5.6. Hướng dẫn sử dụng EnvSettings
Sử dụng `EnvSettings` (hoặc alias `Settings`) tại `src/app/config/settings.py` để đọc toàn bộ cấu hình từ file `.env` ở thư mục gốc (`BASE_DIR/.env`), hoạt động độc lập với Working Directory:

```python
from src.app.config import EnvSettings, get_settings

# Lấy instance Singleton dùng chung (hoặc EnvSettings(custom_path) để tạo bản riêng)
settings = get_settings()

# Truy cập nhanh các biến chuẩn (.env.example)
api_key = settings.google_api_key
mongo_uri = settings.mongodb_uri
mongo_user = settings.mongodb_username
mongo_pass = settings.mongodb_password

# Đọc mọi biến khác trong .env kèm ép kiểu an toàn
debug = settings.get_bool("DEBUG_MODE", default=False)
workers = settings.get_int("MAX_WORKERS", default=4)
meme_dir = settings.get_path("MEME_DIR")
required_val = settings.get_required("GOOGLE_API_KEY")
settings.validate_required(["MONGODB_URI", "GOOGLE_API_KEY"])

# Nạp lại cấu hình khi file .env thay đổi & đồng bộ sang os.environ khi cần cho SDK ngoài
settings.reload()
settings.apply_to_environ()
```

- **Bảo mật khi log/debug:** Luôn dùng `settings.to_safe_dict()` hoặc `repr(settings)` (đã tự động che API key, password và mật khẩu trong URI); tuyệt đối không log `settings.as_dict()` hay các giá trị bí mật thô.
---

## 6. Ghi chú mở rộng (TODO / Future Scope)
- [ ] Xác định rõ thư viện Qt sử dụng (`PyQt6` hay `PySide6`).
- [ ] Chốt quy tắc đặt tên mã ảnh cụ thể (me<số thứ tự>.).
