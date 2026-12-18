from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse
from starlette.convertors import StringConvertor, register_url_convertor

from auth import Organizer, require_scheduling_organizer
from errors import NOT_FOUND_BODY
from planned_api import (
    CYCLE_ID, FORBIDDEN, MY_RESPONSE, NOT_FOUND, OPEN_CYCLE, UNAUTHORIZED, CycleEnvelope,
)
from services.scheduling_detail import get_cycle

PATH = "/api/scheduling/{cycle_id}"
# 調整回の下に並ぶ固定のパス（GET /api/scheduling/setup）を、調整回IDとして扱わない。
RESERVED_CYCLE_IDS = ("setup",)


class CycleIdConvertor(StringConvertor):
    regex = "(?!(?:" + "|".join(RESERVED_CYCLE_IDS) + ")$)[^/]+"


register_url_convertor("cycle_id", CycleIdConvertor())

CYCLE_EXAMPLES = {
    "collecting": {"cycle": OPEN_CYCLE},
    "aggregated": {"cycle": {
        **OPEN_CYCLE, "status": "aggregated", "my_response": MY_RESPONSE,
        "progress": {"submitted": 5, "total": 5},
        "result": {"eligible_candidate_ids": ["cand_23"]},
    }},
    "no_match": {"cycle": {
        **OPEN_CYCLE, "status": "no_match", "result": {"reason": "no_eligible_candidate"},
    }},
}

router = APIRouter(tags=["日程調整"])


def add_cycle_examples(schema: dict) -> None:
    """FastAPI の OpenAPI 生成時に除かれる必須の null 値も、応答例に含める。"""
    operation = schema["paths"][PATH]["get"]
    # 調整回IDは任意の文字列で検証エラーにならないため、FastAPI が自動で加える 422 を除く。
    del operation["responses"]["422"]
    operation["responses"]["200"]["content"]["application/json"]["examples"] = {
        name: {"value": value} for name, value in CYCLE_EXAMPLES.items()
    }


@router.get(
    "/api/scheduling/{cycle_id:cycle_id}",
    summary="調整回の詳細",
    description=(
        "固定した候補日時、本人の回答、回答人数を取得する。集計後は日程登録で選べる候補日を返す。"
        "回答対象者に含まれない運営も閲覧でき、その場合の本人の回答は null。"
    ),
    operation_id="get_scheduling_cycle",
    response_model=CycleEnvelope,
    # 会場の任意項目は、登録されているものだけを返す。
    response_model_exclude_unset=True,
    response_description="調整回の最新状態。",
    openapi_extra={"security": [{"CloudflareAccess": []}]},
    responses={401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
)
async def get_scheduling_cycle(
    request: Request,
    cycle_id: Annotated[str, Path(description="調整回のID。", examples=[CYCLE_ID])],
    organizer: Organizer = Depends(require_scheduling_organizer),
) -> Any:
    cycle = await get_cycle(request.scope["env"].DB, cycle_id, organizer.id)
    if cycle is None:
        return JSONResponse(NOT_FOUND_BODY, status_code=404)
    return cycle
