from fastapi import APIRouter, Depends

from auth import Organizer, require_organizer
from errors import FORBIDDEN_BODY, UNAUTHORIZED_BODY
from schemas import ApiError, OrganizerIdentity

router = APIRouter()


@router.get(
    "/api/me",
    tags=["運営認証"],
    summary="ログイン中の運営メンバー",
    description=(
        "Cloudflare Access の署名付き JWT を検証し、D1 に登録された本人の権限を返す。"
        "日程登録と日程調整の利用には permissions.access_scheduling が true であることが必要。"
    ),
    operation_id="get_organizer_identity",
    response_description="メールアドレスと権限。",
    openapi_extra={"security": [{"CloudflareAccess": []}]},
    responses={
        200: {"content": {"application/json": {"example": {
            "email": "organizer@example.com", "permissions": {"access_scheduling": True},
        }}}},
        401: {
            "model": ApiError,
            "description": "Workerに届いた認証情報が無効または期限切れ。",
            "content": {"application/json": {"example": UNAUTHORIZED_BODY}},
        },
        403: {
            "model": ApiError,
            "description": "運営メンバーとして登録されていない。",
            "content": {"application/json": {"example": FORBIDDEN_BODY}},
        },
    },
)
async def get_organizer_identity(organizer: Organizer = Depends(require_organizer)) -> OrganizerIdentity:
    return organizer
