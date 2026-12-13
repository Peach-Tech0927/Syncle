"""GET /api/activities (GET担当)。"""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

import store
from errors import VALIDATION_ERROR_BODY
from schemas import MONTH_PATTERN, ActivityList, ApiError

router = APIRouter(tags=["活動予定"])

EXAMPLE = {
    "month": "2027-01",
    "time_zone": "Asia/Tokyo",
    "items": [
        {
            "id": "act_20270122",
            "kind": "activity",
            "title": "対面活動",
            "status": "confirmed",
            "location": {"venue": "9", "room": "405"},
            "occurrences": [{
                "date": "2027-01-22",
                "starts_at": "2027-01-22T17:00:00+09:00",
                "ends_at": "2027-01-22T20:00:00+09:00",
            }],
        },
        {
            "id": "evt_20270124_exchange",
            "kind": "event",
            "title": "地域交流フェスティバル",
            "status": "confirmed",
            "location": {"type": "external_venue", "venue": "市民交流センター"},
            "occurrences": [{
                "date": "2027-01-24",
                "starts_at": "2027-01-24T14:00:00+09:00",
                "ends_at": "2027-01-24T16:00:00+09:00",
            }],
        },
    ],
    "notes": [{"date": "2027-01-08", "label": "活動準備日"}],
}


@router.get(
    "/api/activities",
    summary="月間活動一覧を取得",
    description="指定した月に開催日がある掲載済みの対面活動・イベントと、その月の注記を返します。",
    response_model=ActivityList,
    # 会場の任意項目は、登録されているものだけを返す。
    response_model_exclude_unset=True,
    responses={
        200: {
            "description": "月間の活動一覧。予定や注記がない場合は対応する配列が空。",
            "content": {"application/json": {"example": EXAMPLE}},
        },
        422: {
            "model": ApiError,
            "description": "month が未指定、または YYYY-MM 形式の正しい月ではない。",
            "content": {"application/json": {"example": VALIDATION_ERROR_BODY}},
        },
    },
)
async def get_activities(
    request: Request,
    month: Annotated[str, Query(
        pattern=MONTH_PATTERN,
        description="日本時間の対象月（YYYY-MM）。",
        examples=["2027-01"],
    )],
) -> dict[str, Any]:
    return await store.list_month_activities(request.scope["env"], month)
