"""API 共通のエラー応答。"""

from fastapi import Request
from fastapi.responses import JSONResponse

from schemas import ApiError, ErrorDetail


def error_body(code: str, message: str) -> dict:
    return ApiError(error=ErrorDetail(code=code, message=message)).model_dump(exclude_none=True)


VALIDATION_ERROR_BODY = error_body("validation_error", "入力内容を確認してください。")
NOT_FOUND_BODY = error_body("not_found", "指定されたデータが見つかりません。")
UNAUTHORIZED_BODY = error_body("unauthenticated", "運営ページでログインしてください。")
FORBIDDEN_BODY = error_body("forbidden", "この操作を行う権限がありません。")
CYCLE_EXISTS_BODY = error_body("cycle_already_exists", "同じ月の調整回が登録済みです。")
ANSWERS_CLOSED_BODY = error_body("answers_closed", "回答受付は終了しました。")
IDEMPOTENCY_CONFLICT_BODY = error_body("idempotency_key_reused", "同じキーで異なる内容は登録できません。")


class AccessError(Exception):
    """Cloudflare Access の認証（401）または運営権限（403）の失敗。"""

    def __init__(self, status: int):
        self.status = status


class ApiFailure(Exception):
    """ApiError の本文で返す業務上の失敗。"""

    def __init__(self, status: int, body: dict):
        self.status = status
        self.body = body


async def handle_api_failure(_request: Request, failure: ApiFailure) -> JSONResponse:
    """業務上の失敗を ApiError の形式で返す。"""
    return JSONResponse(failure.body, status_code=failure.status)


class ConflictError(Exception):
    """登録済みのデータや受付状況との競合（409）。"""

    def __init__(self, body: dict):
        self.body = body


async def handle_validation_error(_request: Request, _error: Exception) -> JSONResponse:
    """入力の検証エラーを ApiError の形式で返す。"""
    return JSONResponse(VALIDATION_ERROR_BODY, status_code=422)


async def handle_access_error(_request: Request, error: AccessError) -> JSONResponse:
    """認証・権限の失敗を ApiError の形式で返す。"""
    body = UNAUTHORIZED_BODY if error.status == 401 else FORBIDDEN_BODY
    return JSONResponse(body, status_code=error.status, headers={"Cache-Control": "private, no-store"})


async def handle_conflict_error(_request: Request, error: ConflictError) -> JSONResponse:
    """データの競合を ApiError の形式で返す。"""
    return JSONResponse(error.body, status_code=409)
