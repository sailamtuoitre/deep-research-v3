"""Lỗi nghiệp vụ dùng chung cho các module backend."""


class BusinessError(Exception):
    """Lớp gốc cho các lỗi phát sinh từ quy tắc nghiệp vụ."""


class BusinessRuleViolation(BusinessError):
    """Dữ liệu hoặc thao tác vi phạm một quy tắc nghiệp vụ."""


class BusinessConflict(BusinessRuleViolation):
    """Trạng thái hiện tại không cho phép thực hiện thao tác."""


class ResourceNotFound(BusinessError):
    """Không tìm thấy đối tượng nghiệp vụ được yêu cầu."""
