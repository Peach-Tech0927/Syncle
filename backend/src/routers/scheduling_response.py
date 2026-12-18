from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Request

from auth import Organizer, require_scheduling_organizer
from planned_api import (
    ANSWERS_CLOSED, CYCLE_ID, FORBIDDEN, MY_RESPONSE, NOT_FOUND, UNAUTHORIZED, VALIDATION_ERROR,
    response,
)
from schemas import ApiError, ResponseSelection, SavedResponse
from services.scheduling_response import save_my_response

router = APIRouter()


@router.put(
    "/api/scheduling/{cycle_id}/my-response",
    tags=["日程調整"],
    summary="本人の参加可能日を保存",
    description=(
        "選んだ日を参加可、残りを参加不可として回答を保存する。"
        "本人の識別には Worker が検証した Cloudflare Access の認証情報を使う。"
    ),
    operation_id="save_scheduling_response",
    response_description="保存後の回答と回答人数。",
    openapi_extra={"security": [{"CloudflareAccess": []}]},
    responses={
        200: {"content": {"application/json": {"example": {
            "my_response": MY_RESPONSE, "progress": {"submitted": 4, "total": 5},
        }}}},
        401: UNAUTHORIZED,
        403: FORBIDDEN,
        404: NOT_FOUND,
        409: response("回答受付が終了している。", ApiError, ANSWERS_CLOSED),
        422: VALIDATION_ERROR,
    },
)
async def save_scheduling_response(
    request: Request,
    cycle_id: Annotated[str, Path(
        min_length=1, description="対象データのID。", openapi_examples={"cycle": {"value": CYCLE_ID}},
    )],
    body: Annotated[ResponseSelection, Body(openapi_examples={
        "available_dates": {"value": {"available_candidate_ids": ["cand_23", "cand_24"]}},
        "no_available_dates": {"value": {"available_candidate_ids": []}},
    })],
    organizer: Organizer = Depends(require_scheduling_organizer),
) -> SavedResponse:
    return await save_my_response(request.scope["env"].DB, organizer.id, cycle_id, body)
