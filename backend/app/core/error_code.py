"""Định nghĩa mã lỗi nghiệp vụ chuẩn hóa cho tầng backend."""

from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    """Bảng mã lỗi nghiệp vụ kèm mã trạng thái HTTP và thông điệp mặc định."""

    code: str
    status_code: int
    default_message: str

    def __new__(cls, code: str, status_code: int, default_message: str) -> ErrorCode:
        obj = str.__new__(cls, code)
        obj._value_ = code
        obj.code = code
        obj.status_code = status_code
        obj.default_message = default_message
        return obj

    UNKNOWN_ERROR = ("UNKNOWN_ERROR", 500, "Đã xảy ra lỗi hệ thống không xác định.")
    VALIDATION_ERROR = ("VALIDATION_ERROR", 422, "Dữ liệu đầu vào không hợp lệ.")
    CONFIG_INVALID = ("CONFIG_INVALID", 400, "Cấu hình ứng dụng không hợp lệ.")
    API_KEY_MISSING = ("API_KEY_MISSING", 401, "Chưa cấu hình API Key.")
    IMAGE_DIR_NOT_FOUND = (
        "IMAGE_DIR_NOT_FOUND",
        404,
        "Không tìm thấy thư mục chứa ảnh.",
    )
    UNSUPPORTED_IMAGE_TYPE = (
        "UNSUPPORTED_IMAGE_TYPE",
        415,
        "Định dạng tệp ảnh không được hỗ trợ.",
    )
    IMAGE_TOO_LARGE = (
        "IMAGE_TOO_LARGE",
        413,
        "Dung lượng tệp ảnh vượt quá giới hạn cho phép.",
    )
    IMAGE_ALREADY_EXISTS = (
        "IMAGE_ALREADY_EXISTS",
        409,
        "Ảnh đã tồn tại trong hệ thống.",
    )
    IMAGE_NOT_FOUND = ("IMAGE_NOT_FOUND", 404, "Không tìm thấy ảnh yêu cầu.")
    FILE_RENAME_FAILED = (
        "FILE_RENAME_FAILED",
        500,
        "Không thể đổi tên tệp ảnh theo mã chuẩn hóa.",
    )
    EMBEDDING_FAILED = (
        "EMBEDDING_FAILED",
        502,
        "Không thể tạo vector nhúng cho dữ liệu đầu vào.",
    )
    VECTOR_STORE_ERROR = (
        "VECTOR_STORE_ERROR",
        500,
        "Lỗi thao tác với kho lưu trữ vector.",
    )
    DATA_INTEGRITY_ERROR = (
        "DATA_INTEGRITY_ERROR",
        409,
        "Lỗi toàn vẹn dữ liệu trong cơ sở dữ liệu.",
    )
