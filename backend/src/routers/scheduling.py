from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Header, Query, Request

from auth import Organizer, require_scheduling_organizer
from errors import ANSWERS_CLOSED_BODY, CYCLE_EXISTS_BODY, IDEMPOTENCY_CONFLICT_BODY
from planned_api import (
    ANSWER_DEADLINE, CANDIDATES, CYCLE_SUMMARY, DECISION_DEADLINE, FORBIDDEN, MONTH, OPEN_CYCLE,
    UNAUTHORIZED, VALIDATION_ERROR, response,
)
from schemas import ApiError, CycleEnvelope, CycleList, CycleSetup, Month, OpenCycle, SchedulingMonth
from services import scheduling, scheduling_open_notifications

router = APIRouter(tags=["日程調整"])
PATH = "/api/scheduling"
SETUP_PATH = f"{PATH}/setup"
SECURITY = {"security": [{"CloudflareAccess": []}]}
MONTH_DESCRIPTION = "日本時間の対象月（YYYY-MM）。"

SETUP_EXAMPLE = {
    "kind": "activity",
    "target_month": MONTH,
    "time_zone": "Asia/Tokyo",
    "answer_deadline_at": ANSWER_DEADLINE,
    "decision_deadline_at": DECISION_DEADLINE,
    "existing_cycle_id": None,
}
OPEN_EXAMPLE = {
    "kind": "activity",
    "target_month": MONTH,
    "candidates": [
        {"starts_at": candidate["starts_at"], "ends_at": candidate["ends_at"]} for candidate in CANDIDATES
    ],
}


def add_scheduling_examples(schema: dict) -> None:
    """FastAPI の OpenAPI 生成時に除かれる必須の null 値も、応答例に含める。"""
    for path, method, status, example in (
        (SETUP_PATH, "get", "200", SETUP_EXAMPLE),
        (PATH, "post", "201", {"cycle": OPEN_CYCLE}),
    ):
        content = schema["paths"][path][method]["responses"][status]["content"]
        content["application/json"]["example"] = example


@router.get(
    PATH,
    summary="月間の調整回一覧",
    description="対象月の調整回を取得する。",
    operation_id="list_scheduling_cycles",
    response_model=CycleList,
    openapi_extra=SECURITY,
    responses={
        200: response("調整回一覧。該当する調整回がない場合は cycles が空。", CycleList,
                      {"month": MONTH, "cycles": [CYCLE_SUMMARY]}),
        401: UNAUTHORIZED,
        403: FORBIDDEN,
        422: VALIDATION_ERROR,
    },
)
async def list_scheduling_cycles(
    request: Request,
    month: Annotated[Month, Query(description=MONTH_DESCRIPTION, examples=[MONTH])],
    _organizer: Organizer = Depends(require_scheduling_organizer),
) -> dict[str, Any]:
    return await scheduling.list_cycles(request.scope["env"].DB, month)


@router.get(
    SETUP_PATH,
    summary="回答受付の準備",
    description="回答締切は対象月の前月19日23:59まで、自動調整期限は前月20日中とする。",
    operation_id="get_scheduling_setup",
    openapi_extra=SECURITY,
    responses={
        200: response("締切と既存の調整回ID。", CycleSetup),
        401: UNAUTHORIZED,
        403: FORBIDDEN,
        422: VALIDATION_ERROR,
    },
)
async def get_scheduling_setup(
    request: Request,
    kind: Annotated[Literal["activity"], Query(description="調整対象の種類。", examples=["activity"])],
    target_month: Annotated[SchedulingMonth, Query(description=MONTH_DESCRIPTION, examples=[MONTH])],
    _organizer: Organizer = Depends(require_scheduling_organizer),
) -> CycleSetup:
    return await scheduling.get_setup(request.scope["env"].DB, target_month)


@router.post(
    PATH,
    summary="対面活動の回答受付を開始",
    description=(
        "確認画面で受付開始を確定すると、対象月・候補日時・回答対象者を一括登録する。"
        "回答対象者は、受付開始時点で日程調整の権限を持つ運営メンバー全員。"
        "タイトルと両方の締切はサーバーが設定し、受付中の候補日時は固定する。"
        "登録と同時に、回答画面のリンクと締切を日本時間12時に Discord へ投稿する通知を予約する"
        "（12時を過ぎて開始した場合は翌日12時）。"
    ),
    operation_id=scheduling.OPEN_OPERATION,
    status_code=201,
    openapi_extra=SECURITY,
    responses={
        201: response("回答受付を開始した調整回。", CycleEnvelope),
        401: UNAUTHORIZED,
        403: FORBIDDEN,
        409: response(
            "同じ対象月で登録済み、締切済み、または再送キーが競合している。",
            ApiError,
            examples={
                "already_exists": CYCLE_EXISTS_BODY,
                "deadline_passed": ANSWERS_CLOSED_BODY,
                "idempotency_key_reused": IDEMPOTENCY_CONFLICT_BODY,
            },
        ),
        422: VALIDATION_ERROR,
    },
)
async def open_scheduling_cycle(
    request: Request,
    body: Annotated[OpenCycle, Body(openapi_examples={"activity": {"value": OPEN_EXAMPLE}})],
    idempotency_key: Annotated[str | None, Header(
        alias="Idempotency-Key",
        pattern=r"\S",
        description="登録を再送するときは同じキーを指定する。",
        examples=["9a77948d-ef09-4408-9f92-aaeffddda18d"],
    )] = None,
    organizer: Organizer = Depends(require_scheduling_organizer),
) -> CycleEnvelope:
    env = request.scope["env"]
    return await scheduling.open_cycle(
        env.DB, organizer.id, body, idempotency_key, scheduling_open_notifications.settings(env),
    )
