from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from app.retake_schemas import RetakeApplication
from app.schemas import DTO, Application


class ArrangementWrite(DTO):
    starts_at: AwareDatetime
    duration_minutes: Annotated[int, Field(ge=30, le=240)]
    room: Annotated[str, Field(min_length=1, max_length=60)]
    expected_version: Annotated[int, Field(ge=0)]
    reason: Annotated[str, Field(min_length=2, max_length=500)]


class Arrangement(DTO):
    id: int
    starts_at: datetime
    ends_at: datetime
    room: str
    version: int
    operator_name: str
    updated_at: datetime


class ArrangementRevision(DTO):
    version: int
    starts_at: datetime
    ends_at: datetime
    room: str
    reason: str
    operator_name: str
    created_at: datetime


class ExamDetail(DTO):
    application: Application
    teacher_name: str
    original_exam_at: datetime
    arrangement: Arrangement | None
    revisions: list[ArrangementRevision]


class GradeWrite(DTO):
    score: Annotated[
        Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2, allow_inf_nan=False)
    ]
    expected_version: Annotated[int, Field(ge=0)]
    reason: Annotated[str, Field(min_length=2, max_length=500)]


class ArchiveWrite(DTO):
    expected_version: Annotated[int, Field(ge=1)]
    comment: Annotated[str, Field(min_length=2, max_length=500)]
    confirm: Literal[True]

    @model_validator(mode="before")
    @classmethod
    def explicit_confirmation(cls, data):
        if isinstance(data, dict) and data.get("confirm") is not True:
            raise ValueError("Explicit confirmation required")
        return data


class GradeRevision(DTO):
    version: int
    old_score: float | None
    score: float
    reason: str
    operator_name: str
    created_at: datetime


class GradeArchive(DTO):
    id: int
    grade_version: int
    score: float
    original_score: float
    student_name: str
    student_number: str
    course_code: str
    course_name: str
    term: str
    class_name: str
    teacher_name: str
    comment: str
    archiver_name: str
    archived_at: datetime


class ResultDetail(DTO):
    application: RetakeApplication
    teacher_name: str
    score: float | None
    version: int
    updated_at: datetime | None
    operator_name: str | None
    revisions: list[GradeRevision]
    archive: GradeArchive | None
