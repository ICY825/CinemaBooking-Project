from fastapi.responses import JSONResponse


class UTF8JSONResponse(JSONResponse):
    """Khai báo charset tường minh: thiếu nó, một số client (ví dụ Windows PowerShell 5.1)
    đọc response theo Latin-1 và làm hỏng tiếng Việt."""

    media_type = "application/json; charset=utf-8"
