"""実装済みのルートと仕様案（planned_api.py）で共有する API の型。"""

from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, RootModel

# 年は 0001〜9999、月は 01〜12。\d は全角数字にも一致するため [0-9] を使う。
MONTH_PATTERN = (
    r"^([0-9]{3}[1-9]|[0-9]{2}[1-9]0|[0-9][1-9]00|[1-9]000)"
    r"-(0[1-9]|1[0-2])$"
)
Month = Annotated[str, Field(pattern=MONTH_PATTERN)]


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


class CalendarNote(BaseModel):
    date: date
    label: str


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
