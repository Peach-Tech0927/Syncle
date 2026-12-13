"""API 共通のエラー応答。"""

from fastapi import Request
from fastapi.responses import JSONResponse

VALIDATION_ERROR_BODY = {
    "error": {"code": "validation_error", "message": "入力内容を確認してください。"}
}


async def handle_validation_error(_request: Request, _error: Exception) -> JSONResponse:
    """入力の検証エラーを ApiError の形式で返す。"""
    return JSONResponse(VALIDATION_ERROR_BODY, status_code=422)
