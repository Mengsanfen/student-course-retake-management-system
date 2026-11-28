from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app import outcome_repository as repo
from app import outcome_service as service
from app.database import transaction
from app.outcome_schemas import ArchiveWrite, ArrangementWrite, ExamDetail, GradeWrite, ResultDetail
from app.retake_api import ActorDependency, csrf_documentation
from app.schemas import Page


def create_router(engine):
    router = APIRouter(prefix="/api/v1", tags=["考试安排与成绩"])
    write = [Depends(csrf_documentation)]

    @router.get("/deferral-arrangements", response_model=Page[ExamDetail])
    def exams(
        actor: ActorDependency,
        page: Annotated[int, Query(ge=1, le=100000)] = 1,
        size: Annotated[int, Query(ge=1, le=100)] = 20,
        status: Literal["APPROVED", "SCHEDULED"] | None = None,
    ):
        with transaction(engine) as connection:
            return repo.list_exams(connection, actor, page, size, status)

    @router.get("/deferral-arrangements/{application_id}", response_model=ExamDetail)
    def exam(application_id: int, actor: ActorDependency):
        with transaction(engine) as connection:
            return repo.exam_detail(connection, actor, application_id)

    @router.post(
        "/deferral-arrangements/{application_id}", response_model=ExamDetail, dependencies=write
    )
    def arrange(application_id: int, body: ArrangementWrite, actor: ActorDependency):
        return service.arrange(engine, actor, application_id, body)

    @router.get("/retake-results", response_model=Page[ResultDetail])
    def results(
        actor: ActorDependency,
        page: Annotated[int, Query(ge=1, le=100000)] = 1,
        size: Annotated[int, Query(ge=1, le=100)] = 20,
        status: Literal["ENROLLED", "GRADED", "ARCHIVED"] | None = None,
        class_id: Annotated[int | None, Query(alias="classId", ge=1)] = None,
    ):
        with transaction(engine) as connection:
            return repo.list_results(connection, actor, page, size, status, class_id)

    @router.get("/retake-results/{application_id}", response_model=ResultDetail)
    def result(application_id: int, actor: ActorDependency):
        with transaction(engine) as connection:
            return repo.result_detail(connection, actor, application_id)

    @router.post(
        "/retake-results/{application_id}/grades", response_model=ResultDetail, dependencies=write
    )
    def grade(application_id: int, body: GradeWrite, actor: ActorDependency):
        return service.record_grade(engine, actor, application_id, body)

    @router.post(
        "/retake-results/{application_id}/archive", response_model=ResultDetail, dependencies=write
    )
    def archive(application_id: int, body: ArchiveWrite, actor: ActorDependency):
        return service.archive_grade(engine, actor, application_id, body)

    return router
