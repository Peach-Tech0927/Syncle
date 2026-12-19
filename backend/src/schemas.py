"""実装済みのルートと仕様案（planned_api.py）で共有する API の型。"""

from datetime import date, timedelta, timezone
from typing import Annotated, Literal

from pydantic import (
    AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, RootModel,
    field_validator, model_validator,
)

JST = timezone(timedelta(hours=9), name="JST")

# 年は 0001〜9999、月は 01〜12。\d は全角数字にも一致するため [0-9] を使う。
MONTH_PATTERN = (
    r"^([0-9]{3}[1-9]|[0-9]{2}[1-9]0|[0-9][1-9]00|[1-9]000)"
    r"-(0[1-9]|1[0-2])$"
)
Month = Annotated[str, Field(pattern=MONTH_PATTERN)]


def _has_previous_month(month: str) -> str:
    if month == "0001-01":
        raise ValueError("締切を設定できる前月がありません。")
    return month


# 締切が前月にあるため、前月を表せる月だけを受け付ける。
SchedulingMonth = Annotated[Month, AfterValidator(_has_previous_month)]


def _reject_fractional_seconds(value):
    # 日時は秒単位で保存する。datetime はマイクロ秒より細かい桁を切り捨てるため、変換前の値で秒未満を拒否する。
    if isinstance(value, str) and ("." in value or "," in value):
        raise ValueError("秒未満は指定できません。")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("秒未満は指定できません。")
    return value


class ActivityClassroom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    venue: str = Field(pattern=r"^[0-9]+$", description="「号館」を除いた建物番号。", examples=["9"])
    room: str = Field(pattern=r"^[0-9]+$", description="「号室」を除いた教室番号。", examples=["405"])


class Classroom(BaseModel):
    type: Literal["classroom"]
    venue: str
    room: str


class ExternalVenue(BaseModel):
    type: Literal["external_venue"]
    venue: str
    area: str | None = None
    address: str | None = None
    map_url: HttpUrl | None = None


Location = Annotated[Classroom | ExternalVenue, Field(discriminator="type")]


class Occurrence(BaseModel):
    date: date
    starts_at: AwareDatetime | None
    ends_at: AwareDatetime | None

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def reject_fractional_seconds(cls, value):
        return _reject_fractional_seconds(value)


class ActivitySummary(BaseModel):
    id: str
    title: str
    status: Literal["confirmed", "completed"]
    occurrences: list[Occurrence]


class ScheduledActivitySummary(ActivitySummary):
    kind: Literal["activity"]
    location: ActivityClassroom | None


class EventSummary(ActivitySummary):
    kind: Literal["event"]
    location: Location | None


class RegistrationContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    register_google_calendar: bool = Field(
        default=True, strict=True,
        description="共有 Google カレンダーに開催日ごとに登録する。時刻のない日は終日予定にする。",
    )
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


class CalendarNote(BaseModel):
    date: date
    label: str
    category: Literal["school"] | None = Field(
        default=None, description="学校関係の予定なら `school`。通常の注記では省略する。",
    )
    description: str | None = Field(
        default=None, description="学校関係の予定の補足（祝日授業日なら祝日名）。",
    )


class ActivityList(BaseModel):
    month: Month
    time_zone: Literal["Asia/Tokyo"]
    items: list[Annotated[ScheduledActivitySummary | EventSummary, Field(discriminator="kind")]]
    notes: list[CalendarNote]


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


class ErrorDetail(BaseModel):
    code: str
    message: str
    activity_id: str | None = Field(default=None, description="二重掲載の際に返す既存の予定ID。")


class ApiError(BaseModel):
    error: ErrorDetail


class OrganizerPermissions(BaseModel):
    access_scheduling: bool


class OrganizerIdentity(BaseModel):
    email: str = Field(json_schema_extra={"format": "email"})
    permissions: OrganizerPermissions


class Organizer(OrganizerIdentity):
    """認証済みの運営メンバー。id は D1 の organizers.id。"""

    id: str


CycleStatus = Literal["collecting", "processing", "aggregated", "no_match"]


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

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def reject_fractional_seconds(cls, value):
        return _reject_fractional_seconds(value)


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


class Candidate(CandidateTimes):
    id: str
    location: Location | None = None


class OpenCycle(BaseModel):
    kind: Literal["activity"]
    target_month: SchedulingMonth
    candidates: list[CandidateTimes] = Field(
        min_length=1, description="対象月の日本時間で同じ日付につき1枠。開始と終了は同日。"
    )

    @model_validator(mode="after")
    def check_candidates(self):
        """候補日時を日本時間の開始順に揃え、対象月の同日内で1日1枠になっているかを確認する。"""
        try:
            times = sorted(
                (item.starts_at.astimezone(JST), item.ends_at.astimezone(JST)) for item in self.candidates
            )
        except OverflowError:
            raise ValueError("日時が範囲外です。") from None
        dates = {start.date() for start, _ in times}
        if len(dates) != len(times):
            raise ValueError("候補日時は1日1枠です。")
        for start, end in times:
            if start >= end or start.date() != end.date():
                raise ValueError("開始と終了は同じ日の正しい順序で指定してください。")
            if start.date().isoformat()[:7] != self.target_month:
                raise ValueError("候補日時は対象月の日付で指定してください。")
        self.candidates = [CandidateTimes(starts_at=start, ends_at=end) for start, end in times]
        return self


class Progress(BaseModel):
    submitted: int = Field(ge=0)
    total: int = Field(ge=0)


class ResponseSelection(BaseModel):
    available_candidate_ids: list[str] = Field(
        description="参加可能な候補日のID。空配列は全候補日で参加不可という回答。",
        json_schema_extra={"uniqueItems": True},
    )

    @field_validator("available_candidate_ids")
    @classmethod
    def reject_duplicates(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("候補日のIDが重複しています。")
        return value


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
