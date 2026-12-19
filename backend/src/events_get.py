"""活動一覧と活動詳細を取得する API (GET担当)。"""

from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import JSONResponse

import store
from errors import NOT_FOUND_BODY, VALIDATION_ERROR_BODY
from schemas import MONTH_PATTERN, ActivityDetail, ActivityList, ApiError

router = APIRouter(tags=["活動予定"])

LIST_EXAMPLE = {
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
    "notes": [
        {"date": "2027-01-08", "label": "活動準備日"},
        {"date": "2027-01-11", "label": "祝日授業日", "category": "school", "description": "成人の日"},
    ],
}
DETAIL_EXAMPLE = {
    **LIST_EXAMPLE["items"][1],
    "description": "地域の団体と交流するイベントに参加します。",
    "participant_note": "会場の正面入口に集合してください。",
    "official_event_url": "https://example.com/events/exchange-festival",
    "google_calendar": {
        "status": "registered",
        "event_url": "https://calendar.google.com/calendar/event?eid=example",
    },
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
            "content": {"application/json": {"example": LIST_EXAMPLE}},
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


@router.get(
    "/api/activities/{activity_id}",
    summary="活動詳細を取得",
    description="予定の全開催日、会場、参加案内、公式URL、共有カレンダーの連携状況を返します。",
    response_model=ActivityDetail,
    # 会場の任意項目は、登録されているものだけを返す。
    response_model_exclude_unset=True,
    responses={
        200: {
            "description": "活動詳細。",
            "content": {"application/json": {"example": DETAIL_EXAMPLE}},
        },
        404: {
            "model": ApiError,
            "description": "指定された予定が見つからない。",
            "content": {"application/json": {"example": NOT_FOUND_BODY}},
        },
    },
)
async def get_activity(
    request: Request,
    activity_id: Annotated[str, Path(description="予定のID。", examples=[DETAIL_EXAMPLE["id"]])],
) -> Any:
    activity = await store.get_activity(request.scope["env"], activity_id)
    if activity is None:
        return JSONResponse(NOT_FOUND_BODY, status_code=404)
    return activity
