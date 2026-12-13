"""公開前の API 契約を OpenAPI に追記する。リクエストを処理するルートは登録しない。"""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, RootModel
from pydantic.json_schema import models_json_schema

from errors import VALIDATION_ERROR_BODY
from schemas import (
    MONTH_PATTERN,
    ActivityClassroom,
    ApiError,
    EventSummary,
    Location,
    Month,
    Occurrence,
    ScheduledActivitySummary,
)

CycleStatus = Literal["collecting", "processing", "aggregated", "no_match"]


class GoogleCalendar(BaseModel):
    status: Literal["pending", "registered", "failed"]
    event_url: HttpUrl | None = Field(description="登録済みの予定を開く URL。")


class ActivityDetailContent(BaseModel):
    description: str | None
    participant_note: str | None
    official_event_url: HttpUrl | None
    google_calendar: GoogleCalendar | None = Field(description="共有カレンダー連携の対象外なら null。")


class ScheduledActivityDetail(ScheduledActivitySummary, ActivityDetailContent):
    pass


class EventDetail(EventSummary, ActivityDetailContent):
    pass


class ActivityDetail(RootModel[
    Annotated[ScheduledActivityDetail | EventDetail, Field(discriminator="kind")]
]):
    pass


class OrganizerPermissions(BaseModel):
    access_scheduling: bool


class OrganizerIdentity(BaseModel):
    email: str = Field(json_schema_extra={"format": "email"})
    permissions: OrganizerPermissions


class CycleSummary(BaseModel):
    id: str
    kind: Literal["activity"]
    title: str
    status: CycleStatus


class CycleList(BaseModel):
    month: Month
    cycles: list[CycleSummary]


class CycleSetup(BaseModel):
    kind: Literal["activity"]
    target_month: Month
    time_zone: Literal["Asia/Tokyo"]
    answer_deadline_at: AwareDatetime
    decision_deadline_at: AwareDatetime
    existing_cycle_id: str | None


class CandidateTimes(BaseModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime


class Candidate(CandidateTimes):
    id: str
    location: Location | None = None


class OpenCycle(BaseModel):
    kind: Literal["activity"]
    target_month: Month
    candidates: list[CandidateTimes] = Field(
        min_length=1, description="対象月の日本時間で同じ日付につき1枠。開始と終了は同日。"
    )


class Progress(BaseModel):
    submitted: int = Field(ge=0)
    total: int = Field(ge=0)


class ResponseSelection(BaseModel):
    available_candidate_ids: list[str] = Field(
        description="参加可能な候補日のID。空配列は全候補日で参加不可という回答。",
        json_schema_extra={"uniqueItems": True},
    )


class MyResponse(ResponseSelection):
    submitted_at: AwareDatetime


class SavedResponse(BaseModel):
    my_response: MyResponse
    progress: Progress


class EligibleCandidates(BaseModel):
    eligible_candidate_ids: list[str] = Field(min_length=1)


class NoEligibleCandidate(BaseModel):
    reason: Literal["no_eligible_candidate"]


class Cycle(CycleSummary):
    target_month: Month
    answer_deadline_at: AwareDatetime
    decision_deadline_at: AwareDatetime
    candidates: list[Candidate]
    progress: Progress
    my_response: MyResponse | None
    result: EligibleCandidates | NoEligibleCandidate | None = Field(
        description="受付中・集計中は null。集計後は登録できる候補日ID、未確定の場合は理由。"
    )


class CycleEnvelope(BaseModel):
    cycle: Cycle


class RegistrationCandidate(CandidateTimes):
    cycle_id: str
    candidate_id: str
    title: str
    available_count: int = Field(ge=0)
    registration_status: Literal["unregistered", "registered"]
    activity_id: str | None


class RegistrationCandidateList(BaseModel):
    month: Month
    items: list[RegistrationCandidate]


class RegistrationContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    description: str | None = None
    participant_note: str | None = None


class RegisterScheduledActivity(RegistrationContent):
    kind: Literal["activity"]
    cycle_id: str
    candidate_id: str
    location: ActivityClassroom | None = None


class RegisterEvent(RegistrationContent):
    kind: Literal["event"]
    location: Location | None = None
    occurrences: list[Occurrence] = Field(min_length=1)
    official_event_url: HttpUrl | None = None


class RegisterActivity(RootModel[
    Annotated[RegisterScheduledActivity | RegisterEvent, Field(discriminator="kind")]
]):
    pass


# サンプルには異なる操作時点のデータを使う。
MONTH = "2027-01"
CYCLE_ID = "sch_202701"
CYCLE_TITLE = "2027年1月の対面活動"
ANSWER_DEADLINE = "2026-12-19T23:59:59+09:00"
DECISION_DEADLINE = "2026-12-20T23:59:59+09:00"
CANDIDATES = [
    {
        "id": f"cand_{day}",
        "starts_at": f"2027-01-{day}T14:00:00+09:00",
        "ends_at": f"2027-01-{day}T16:00:00+09:00",
        "location": None,
    }
    for day in (16, 23, 24)
]
CLASSROOM = {"venue": "9", "room": "405"}
EVENT_LOCATION = {"type": "external_venue", "venue": "市民交流センター"}
EVENT_OCCURRENCES = [
    {
        "date": "2027-01-24",
        "starts_at": "2027-01-24T14:00:00+09:00",
        "ends_at": "2027-01-24T16:00:00+09:00",
    }
]
OFFICIAL_EVENT_URL = "https://example.com/events/exchange-festival"
EVENT = {
    "id": "evt_20270124_exchange",
    "kind": "event",
    "title": "地域交流フェスティバル",
    "status": "confirmed",
    "location": EVENT_LOCATION,
    "occurrences": EVENT_OCCURRENCES,
}
EVENT_DETAIL = {
    **EVENT,
    "description": "地域の団体と交流するイベントに参加します。",
    "participant_note": "会場の正面入口に集合してください。",
    "official_event_url": OFFICIAL_EVENT_URL,
    "google_calendar": {
        "status": "registered",
        "event_url": "https://calendar.google.com/calendar/event?eid=example",
    },
}
ACTIVITY_REGISTRATION = {
    "kind": "activity",
    "cycle_id": CYCLE_ID,
    "candidate_id": "cand_23",
    "title": CYCLE_TITLE,
    "location": CLASSROOM,
    "description": "チームで制作を進めます。",
    "participant_note": "ノートPCを持参してください。",
}
EVENT_REGISTRATION = {
    "kind": "event",
    "title": EVENT["title"],
    "location": EVENT_LOCATION,
    "occurrences": EVENT_OCCURRENCES,
    "official_event_url": OFFICIAL_EVENT_URL,
}
ACTIVITY_DETAIL = {
    "id": "act_20270123",
    "kind": "activity",
    "title": CYCLE_TITLE,
    "status": "confirmed",
    "location": CLASSROOM,
    "occurrences": [
        {
            "date": "2027-01-23",
            "starts_at": CANDIDATES[1]["starts_at"],
            "ends_at": CANDIDATES[1]["ends_at"],
        }
    ],
    "description": ACTIVITY_REGISTRATION["description"],
    "participant_note": ACTIVITY_REGISTRATION["participant_note"],
    "official_event_url": None,
    "google_calendar": {"status": "pending", "event_url": None},
}
CYCLE_SUMMARY = {"id": CYCLE_ID, "kind": "activity", "title": CYCLE_TITLE, "status": "collecting"}
SETUP = {
    "kind": "activity",
    "target_month": MONTH,
    "time_zone": "Asia/Tokyo",
    "answer_deadline_at": ANSWER_DEADLINE,
    "decision_deadline_at": DECISION_DEADLINE,
    "existing_cycle_id": None,
}
OPEN_CYCLE = {
    **CYCLE_SUMMARY,
    "target_month": MONTH,
    "answer_deadline_at": ANSWER_DEADLINE,
    "decision_deadline_at": DECISION_DEADLINE,
    "candidates": CANDIDATES,
    "progress": {"submitted": 0, "total": 5},
    "my_response": None,
    "result": None,
}
MY_RESPONSE = {
    "submitted_at": "2026-12-15T19:30:00+09:00",
    "available_candidate_ids": ["cand_23", "cand_24"],
}


def json_content(model, example=None, *, examples=None):
    media_type = {"schema": {"$ref": f"#/components/schemas/{model.__name__}"}}
    if example is not None:
        media_type["example"] = example
    if examples is not None:
        media_type["examples"] = {name: {"value": value} for name, value in examples.items()}
    return {"application/json": media_type}


def response(description, model, example=None, *, examples=None):
    return {"description": description, "content": json_content(model, example, examples=examples)}


def error(code, message, **details):
    return {"error": {"code": code, "message": message, **details}}


UNAUTHORIZED = response(
    "Workerに届いた認証情報が無効または期限切れ。",
    ApiError,
    error("unauthenticated", "運営ページでログインしてください。"),
)
FORBIDDEN = response(
    "運営権限、またはこの調整回への回答権限が不足している。",
    ApiError,
    error("forbidden", "この操作を行う権限がありません。"),
)
NOT_FOUND = response(
    "指定された予定または調整回が見つからない。",
    ApiError,
    error("not_found", "指定されたデータが見つかりません。"),
)
VALIDATION_ERROR = response(
    "入力が仕様と一致しない。",
    ApiError,
    VALIDATION_ERROR_BODY,
)
IDEMPOTENCY_CONFLICT = error("idempotency_key_reused", "同じキーで異なる内容は登録できません。")
ANSWERS_CLOSED = error("answers_closed", "回答受付は終了しました。")


def parameter(name, location, schema, description, *, required=True, example=None):
    value = {
        "name": name, "in": location, "required": required,
        "schema": schema, "description": description,
    }
    if example is not None:
        value["example"] = example
    return value


def month_parameter(name="month"):
    return parameter(
        name, "query", {"type": "string", "pattern": MONTH_PATTERN},
        "日本時間の対象月（YYYY-MM）。", example=MONTH,
    )


def id_parameter(name, example):
    return parameter(name, "path", {"type": "string", "minLength": 1}, "対象データのID。", example=example)


IDEMPOTENCY_KEY = parameter(
    "Idempotency-Key", "header", {"type": "string", "minLength": 1},
    "登録を再送するときは同じキーを指定する。",
    required=False, example="9a77948d-ef09-4408-9f92-aaeffddda18d",
)


def operation(
    tag, summary, description, operation_id, responses, *,
    organizer=False, parameters=(), request_body=None,
):
    spec = {
        "tags": [tag],
        "summary": summary,
        "description": f"**仕様案（未実装）**\n\n{description}",
        "operationId": operation_id,
        "responses": {
            **({"401": UNAUTHORIZED, "403": FORBIDDEN} if organizer else {}),
            **responses,
        },
        "x-implementation-status": "planned",
    }
    if organizer:
        spec["security"] = [{"CloudflareAccess": []}]
    if parameters:
        spec["parameters"] = list(parameters)
    if request_body is not None:
        spec["requestBody"] = {"required": True, "content": request_body}
    return spec


ACTIVITIES = "活動予定（仕様案）"
IDENTITY = "運営認証（仕様案）"
SCHEDULING = "日程調整（仕様案）"
REGISTRATION = "日程登録（仕様案）"

PLANNED_PATHS = {
    "/api/activities/{activity_id}": {
        "get": operation(
            ACTIVITIES, "活動詳細", "予定の全開催日、当日の案内、公式URL、共有カレンダーの連携結果を取得する。",
            "get_activity",
            {"200": response("活動詳細。", ActivityDetail, EVENT_DETAIL), "404": NOT_FOUND},
            parameters=(id_parameter("activity_id", EVENT["id"]),),
        ),
    },
    "/api/me": {
        "get": operation(
            IDENTITY, "ログイン中の運営メンバー", "Cloudflare Access の認証情報から本人を特定する。",
            "get_organizer_identity",
            {"200": response("メールアドレスと権限。", OrganizerIdentity,
                             {"email": "organizer@example.com", "permissions": {"access_scheduling": True}})},
            organizer=True,
        ),
    },
    "/api/scheduling": {
        "get": operation(
            SCHEDULING, "月間の調整回一覧", "対象月の調整回を取得する。",
            "list_scheduling_cycles",
            {"200": response("調整回一覧。該当する調整回がない場合は cycles が空。",
                             CycleList, {"month": MONTH, "cycles": [CYCLE_SUMMARY]}),
             "422": VALIDATION_ERROR},
            organizer=True, parameters=(month_parameter(),),
        ),
        "post": operation(
            SCHEDULING, "対面活動の回答受付を開始",
            "確認画面で受付開始を確定すると、対象月・候補日時・回答対象者を一括登録する。"
            "タイトルと両方の締切はサーバーが設定し、受付中の候補日時は固定する。",
            "open_scheduling_cycle",
            {
                "201": response("回答受付を開始した調整回。", CycleEnvelope, {"cycle": OPEN_CYCLE}),
                "409": response(
                    "同じ対象月で登録済み、締切済み、または再送キーが競合している。",
                    ApiError,
                    examples={
                        "already_exists": error("cycle_already_exists", "同じ月の調整回が登録済みです。"),
                        "deadline_passed": ANSWERS_CLOSED,
                        "idempotency_key_reused": IDEMPOTENCY_CONFLICT,
                    },
                ),
                "422": VALIDATION_ERROR,
            },
            organizer=True, parameters=(IDEMPOTENCY_KEY,),
            request_body=json_content(
                OpenCycle,
                {
                    "kind": "activity",
                    "target_month": MONTH,
                    "candidates": [
                        {"starts_at": candidate["starts_at"], "ends_at": candidate["ends_at"]}
                        for candidate in CANDIDATES
                    ],
                },
            ),
        ),
    },
    "/api/scheduling/setup": {
        "get": operation(
            SCHEDULING, "回答受付の準備",
            "月次の対面活動の回答締切は対象月の前月19日23:59まで、自動調整期限は前月20日中とする案。",
            "get_scheduling_setup",
            {"200": response("締切と既存の調整回ID。", CycleSetup, SETUP), "422": VALIDATION_ERROR},
            organizer=True,
            parameters=(
                parameter("kind", "query", {"type": "string", "enum": ["activity"]},
                          "調整対象の種類。", example="activity"),
                month_parameter("target_month"),
            ),
        ),
    },
    "/api/scheduling/{cycle_id}": {
        "get": operation(
            SCHEDULING, "調整回の詳細",
            "固定した候補日時、本人の回答、回答人数を取得する。集計後は日程登録で選べる候補日を返す。",
            "get_scheduling_cycle",
            {
                "200": response(
                    "調整回の最新状態。", CycleEnvelope,
                    examples={
                        "collecting": {"cycle": OPEN_CYCLE},
                        "aggregated": {
                            "cycle": {
                                **OPEN_CYCLE, "status": "aggregated", "my_response": MY_RESPONSE,
                                "progress": {"submitted": 5, "total": 5},
                                "result": {"eligible_candidate_ids": ["cand_23"]},
                            }
                        },
                        "no_match": {
                            "cycle": {**OPEN_CYCLE, "status": "no_match",
                                      "result": {"reason": "no_eligible_candidate"}}
                        },
                    },
                ),
                "404": NOT_FOUND,
            },
            organizer=True, parameters=(id_parameter("cycle_id", CYCLE_ID),),
        ),
    },
    "/api/scheduling/{cycle_id}/my-response": {
        "put": operation(
            SCHEDULING, "本人の参加可能日を保存",
            "選んだ日を参加可、残りを参加不可として回答を保存する。"
            "本人の識別には Worker が検証した Cloudflare Access の認証情報を使う。",
            "save_scheduling_response",
            {
                "200": response("保存後の回答と回答人数。", SavedResponse,
                                {"my_response": MY_RESPONSE, "progress": {"submitted": 4, "total": 5}}),
                "404": NOT_FOUND,
                "409": response("回答受付が終了している。", ApiError, ANSWERS_CLOSED),
                "422": VALIDATION_ERROR,
            },
            organizer=True, parameters=(id_parameter("cycle_id", CYCLE_ID),),
            request_body=json_content(
                ResponseSelection, examples={
                    "available_dates": {"available_candidate_ids": ["cand_23", "cand_24"]},
                    "no_available_dates": {"available_candidate_ids": []},
                },
            ),
        ),
    },
    "/api/organizer/activity-candidates": {
        "get": operation(
            REGISTRATION, "掲載できる対面活動候補を取得",
            "日程調整の集計後に登録対象となった日時を月単位で返す。候補日ごとに掲載状況を管理する。",
            "list_activity_registration_candidates",
            {
                "200": response(
                    "集計後の候補日時。未掲載の場合は activity_id が null。",
                    RegistrationCandidateList,
                    {"month": MONTH, "items": [{
                        "cycle_id": CYCLE_ID, "candidate_id": "cand_23", "title": CYCLE_TITLE,
                        "starts_at": CANDIDATES[1]["starts_at"], "ends_at": CANDIDATES[1]["ends_at"],
                        "available_count": 5, "registration_status": "unregistered", "activity_id": None,
                    }]},
                ),
                "422": VALIDATION_ERROR,
            },
            organizer=True, parameters=(month_parameter(),),
        ),
    },
    "/api/organizer/activities": {
        "post": operation(
            REGISTRATION, "対面活動・イベントを掲載",
            "対面活動の開催日時は調整回と候補日のIDから取得する。イベントは開催日時を受け取る。"
            "登録後に活動一覧へ掲載し、Google カレンダー登録と通知は掲載後のジョブで行う。",
            "register_activity",
            {
                "201": response(
                    "掲載済みの予定。活動詳細と共通の形式。",
                    ActivityDetail,
                    examples={
                        "activity": ACTIVITY_DETAIL,
                        "event": {
                            **EVENT_DETAIL,
                            "google_calendar": {"status": "pending", "event_url": None},
                        },
                    },
                ),
                "404": NOT_FOUND,
                "409": response(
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
                "422": VALIDATION_ERROR,
            },
            organizer=True, parameters=(IDEMPOTENCY_KEY,),
            request_body=json_content(
                RegisterActivity, examples={"activity": ACTIVITY_REGISTRATION, "event": EVENT_REGISTRATION},
            ),
        ),
    },
}

API_MODELS = (
    ActivityDetail, OrganizerIdentity, CycleList, CycleSetup, OpenCycle,
    CycleEnvelope, ResponseSelection, SavedResponse, RegistrationCandidateList, RegisterActivity, ApiError,
)


def add_planned_api(schema, registered_operations: set[tuple[str, str]]):
    """FastAPI が生成した既存ルートの仕様に、未実装の操作と型を加える。"""
    _, definitions = models_json_schema(
        [(model, "validation") for model in API_MODELS],
        ref_template="#/components/schemas/{model}",
    )
    components = schema.setdefault("components", {})
    components.setdefault("schemas", {}).update(definitions["$defs"])
    components.setdefault("securitySchemes", {})["CloudflareAccess"] = {
        "type": "apiKey",
        "in": "cookie",
        "name": "CF_Authorization",
        "description": (
            "運営は Cloudflare Access のメール認証を通過してから API を利用する。"
            "Worker では Cf-Access-Jwt-Assertion の署名・発行者・対象アプリ・有効期限を検証する。"
        ),
    }
    for path, operations in PLANNED_PATHS.items():
        for method, spec in operations.items():
            if (method, path) not in registered_operations:
                schema["paths"].setdefault(path, {}).setdefault(method, spec)
