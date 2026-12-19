from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, Request, Response
from fastapi.responses import JSONResponse

from auth import Organizer, require_scheduling_organizer
from errors import NOT_FOUND_BODY, ApiFailure
from planned_api import (
    ACTIVITY_CANDIDATES, ACTIVITY_DETAIL, ACTIVITY_REGISTRATION, EVENT_DETAIL, EVENT_REGISTRATION,
    FORBIDDEN, IDEMPOTENCY_CONFLICT, IDEMPOTENCY_KEY, MONTH, NOT_FOUND, UNAUTHORIZED,
    VALIDATION_ERROR, error, response,
)
from schemas import MONTH_PATTERN, ActivityDetail, ApiError, RegisterActivity, RegistrationCandidateList
from services.activity_candidates import list_activity_candidates
from services.activity_deletion import delete_activity
from services.registration import OPERATION, RegistrationError, register_activity


async def handle_registration_error(_request: Request, exc: RegistrationError) -> JSONResponse:
    """掲載処理の業務エラーを ApiError の形式で返す。"""
    return JSONResponse(exc.body.model_dump(exclude_none=True), status_code=exc.status_code)


router = APIRouter()
PATH = "/api/organizer/activities"
DETAIL_PATH = PATH + "/{activity_id}"
CANDIDATES_PATH = "/api/organizer/activity-candidates"


def add_registration_examples(schema: dict) -> None:
    # FastAPI の OpenAPI 生成時に除かれる必須の null 値も例に含める。
    created = schema["paths"][PATH]["post"]["responses"]["201"]
    created["content"]["application/json"]["examples"] = {
        "activity": {"value": ACTIVITY_DETAIL},
        "event": {"value": {
            **EVENT_DETAIL, "google_calendar": {"status": "pending", "event_url": None},
        }},
    }
    # 予定IDは任意の文字列で検証エラーにならないため、FastAPI が自動で加える 422 を除く。
    del schema["paths"][DETAIL_PATH]["delete"]["responses"]["422"]
    candidates = schema["paths"][CANDIDATES_PATH]["get"]["responses"]["200"]
    candidates["content"]["application/json"]["example"] = ACTIVITY_CANDIDATES


@router.post(
    PATH,
    tags=["日程登録"],
    summary="対面活動・イベントを掲載",
    description=(
        "対面活動の開催日時は調整回と候補日のIDから取得する。イベントは開催日時を受け取る。"
        "掲載後に通知と共有 Google カレンダーへの登録を行う。"
        "register_google_calendar は既定で true。時刻がない日は終日予定とし、"
        "false の場合はカレンダーに登録せず google_calendar に null を返す。"
    ),
    operation_id=OPERATION,
    status_code=201,
    response_description="掲載済みの予定。活動詳細と共通の形式。",
    openapi_extra={"security": [{"CloudflareAccess": []}], "parameters": [IDEMPOTENCY_KEY]},
    responses={
        401: UNAUTHORIZED,
        403: FORBIDDEN,
        404: NOT_FOUND,
        409: response(
            "候補が掲載済み、掲載できる状態にない、または再送キーが競合している。",
            ApiError,
            examples={
                "already_registered": error(
                    "candidate_already_registered", "この候補日は掲載済みです。",
                    activity_id=ACTIVITY_DETAIL["id"],
                ),
                "not_ready": error("candidate_not_ready", "この候補日はまだ掲載できません。"),
                "idempotency_key_reused": IDEMPOTENCY_CONFLICT,
            },
        ),
        422: VALIDATION_ERROR,
    },
)
async def publish_activity(
    request: Request,
    body: Annotated[RegisterActivity, Body(openapi_examples={
        "activity": {"value": ACTIVITY_REGISTRATION},
        "event": {"value": EVENT_REGISTRATION},
    })],
    organizer: Organizer = Depends(require_scheduling_organizer),
) -> ActivityDetail:
    return await register_activity(
        request.scope["env"].DB, organizer.id, body, request.headers.get("Idempotency-Key")
    )


@router.get(
    CANDIDATES_PATH,
    tags=["日程登録"],
    summary="掲載できる対面活動候補を取得",
    description=(
        "日程調整の集計後に登録対象となった日時を月単位で返す。候補日ごとに掲載状況を管理する。"
        "集計済みでない月や候補日がない月は items が空。"
    ),
    operation_id="list_activity_registration_candidates",
    response_description="集計後の候補日時。未掲載の場合は activity_id が null。",
    openapi_extra={"security": [{"CloudflareAccess": []}]},
    responses={
        401: UNAUTHORIZED,
        403: FORBIDDEN,
        422: VALIDATION_ERROR,
    },
)
async def get_activity_candidates(
    request: Request,
    month: Annotated[str, Query(
        pattern=MONTH_PATTERN, description="日本時間の対象月（YYYY-MM）。", examples=[MONTH],
    )],
    _organizer: Organizer = Depends(require_scheduling_organizer),
) -> RegistrationCandidateList:
    return await list_activity_candidates(request.scope["env"].DB, month)


@router.delete(
    DETAIL_PATH,
    tags=["日程登録"],
    summary="対面活動・イベントを削除",
    description=(
        "掲載済みの予定を開催日、共有カレンダーの連携状況、通知ジョブとともに削除する。"
        "未送信の Discord 当日案内は取り消し、送信済みの投稿は残す。"
        "対面活動を削除すると、掲載元の候補日は未掲載に戻り、もう一度掲載できる。"
        "削除済みの予定を指定した場合は 404 を返す。"
    ),
    operation_id="delete_activity",
    status_code=204,
    response_class=Response,
    response_description="削除した。本文はない。",
    openapi_extra={"security": [{"CloudflareAccess": []}]},
    responses={401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
)
async def remove_activity(
    request: Request,
    activity_id: Annotated[str, Path(description="削除する予定のID。", examples=[ACTIVITY_DETAIL["id"]])],
    _organizer: Organizer = Depends(require_scheduling_organizer),
) -> None:
    if not await delete_activity(request.scope["env"].DB, activity_id):
        raise ApiFailure(404, NOT_FOUND_BODY)
