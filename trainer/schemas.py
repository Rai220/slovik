from datetime import date
from typing import Literal

from ninja import Schema
from pydantic import ConfigDict, Field, field_validator

from . import policy


class Body(Schema):
    model_config = ConfigDict(extra="forbid")


class Login(Body):
    role: Literal["child", "parent"]
    code: str = Field(min_length=1, max_length=120)
    device: str = Field(max_length=70, default="Браузер")


class ActivityOptions(Body):
    first_answer: bool
    missing_at: str = Field(pattern=r"^((?:[01]\d|2[0-3]):[0-5]\d)?$")


class Profile(Body):
    activity_ids: list[int] | None = Field(default=None, max_length=150)
    adult: bool | None = None
    name: str = Field(min_length=1, max_length=50)
    daily: int = Field(ge=0, le=policy.MAX_DAILY, default=policy.NEW_PER_DAY)
    lesson_size: int = Field(ge=1, le=policy.MAX_LESSON, default=policy.LESSON_SIZE)
    reminder: str = Field(pattern=r"^((?:[01]\d|2[0-3]):[0-5]\d)?$", default=policy.DEFAULT_REMINDER)

    @field_validator("name")
    @classmethod
    def nonempty(cls, v):
        if not v.strip():
            raise ValueError("Укажите имя")
        return v.strip()


class Key(Body):
    name: str = Field(min_length=1, max_length=50)
    child_ids: list[int] = Field(min_length=1, max_length=150)
    read: bool
    write: bool


class Word(Body):
    type: Literal["word", "irregular_verb"] = "word"
    en: str = Field(min_length=1, max_length=160)
    ru: str = Field(max_length=300, default="")
    forms: dict[str, list[str]] = Field(default_factory=dict)
    answers: list[str] = Field(default_factory=list)
    prompts: dict[str, str] = Field(default_factory=dict)
    example: str = Field(default="", max_length=500)
    transcription: str = Field(default="", max_length=100)
    explanation: str = Field(default="", max_length=500)
    tags: list[str] = Field(default_factory=list, max_length=20)
    draft_id: int | None = None
    conflict: Literal["ask", "separate", "review"] = "ask"


class Group(Body):
    child_ids: list[int] = Field(min_length=1, max_length=150)
    set_name: str = Field(default="", max_length=100)
    dry_run: bool = True


class Batch(Group):
    items: list[dict] = Field(min_length=1, max_length=policy.MAX_BATCH)
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "child_ids": [12, 19],
                "set_name": "Lesson 5",
                "dry_run": True,
                "items": [
                    {"en": "wheel", "ru": "колесо"},
                    {
                        "type": "irregular_verb",
                        "en": "go",
                        "ru": "идти",
                        "forms": {"v1": ["go"], "v2": ["went"], "v3": ["gone"]},
                    },
                ],
            }
        },
    )


class Assign(Group):
    entry_ids: list[int] = Field(min_length=1, max_length=policy.MAX_BATCH)


class TodaySelection(Body):
    packet: str | None = Field(default=None, max_length=64)
    assignment_id: int = Field(gt=0)
    enabled: bool
    day: date
    adult: bool


class SwitchToToday(Body):
    packet: str = Field(min_length=1, max_length=64)
    count: int = Field(ge=0, le=policy.MAX_LESSON * 2)
    phase: Literal["front", "feedback", "know", "unknown"]
    day: date
    adult: bool


class Personal(Body):
    today: date | None = None
    items: list[dict] = Field(min_length=1, max_length=policy.MAX_PERSONAL)


class Flag(Body):
    assignment_id: int
    message: str = Field(min_length=1, max_length=500)


class Advance(Body):
    ack_intro: int | None = None


class Answer(Body):
    question_id: str = Field(max_length=160)
    action: Literal["answer", "hint", "dont_know"]
    answer: str | None = Field(default=None, max_length=300)
    ticket: str | None = Field(default=None, max_length=3000)
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "question_id": "12345678-1234-1234-1234-123456789012",
                "action": "answer",
                "answer": "went",
            }
        },
    )


class Filters(Body):
    include_archived: bool = False
    child_id: int
    start: date | None = Field(alias="from", default=None)
    end: date | None = Field(alias="to", default=None)
    source: Literal["all", "personal", "required", "parent", "hermes"] = "all"
    type: Literal["all", "irregular_verb", "word"] = "all"
    set_name: str = ""
    form: Literal["", "word", "v1", "v2", "v3"] = ""
    result: Literal["", "correct", "wrong", "dont_know", "hint"] = ""
    assignment_id: int | None = None
    q: str = ""
    page: int = Field(ge=1, default=1)
    limit: int = Field(ge=1, le=300, default=100)


class OralResults(Body):
    results: dict[str, Literal["yes", "no", "skip"]]


class Push(Body):
    endpoint: str = Field(max_length=2048)
    keys: dict[str, str]


class Archive(Body):
    active: bool


class RevealChoice(Body):
    question_id: str = Field(max_length=40)
    choice: Literal["know", "dont_know"]


class ConfirmChoice(Body):
    question_id: str = Field(max_length=40)
    mistake: bool = False


class NewFamilyInvite(Body):
    note: str = Field(default="", max_length=70)


class InspectFamilyInvite(Body):
    invite: str = Field(min_length=1, max_length=90)


class ActivateFamily(InspectFamilyInvite):
    key: str = Field(min_length=1, max_length=80)
    device: str = Field(default="Браузер", max_length=70)


class EmptyProfile(Body):
    name: str = Field(min_length=1, max_length=50)


class Dashboard(Filters):
    compact: bool = False
    known: str = Field(default="", max_length=32)
    child_id: int = 0
    view: Literal["home", "progress", "library", "access", "edit"] = "home"
    period: Literal["today", "week", "month", "custom"] = "today"


class PackEvent(Body):
    action: Literal["intro", "answer", "hint", "dont_know", "know", "mistake"]
    answer: str | None = Field(default=None, max_length=300)
    seconds: int = Field(default=0, ge=0, le=policy.MAX_ACTIVE_SECONDS)


class PackOptions(Body):
    more: bool = False


class PackSync(PackOptions):
    lesson_id: int
    packet: str = Field(min_length=1, max_length=64)
    events: list[PackEvent] = Field(max_length=policy.MAX_LESSON * 2)
    phase: Literal["front", "know", "unknown", "feedback", "done"]


class Part(Body):
    key: str = Field(pattern=r"^[a-f0-9]{32}$")
    index: int = Field(ge=1, le=255)
