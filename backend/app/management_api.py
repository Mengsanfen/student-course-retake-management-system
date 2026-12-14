from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import AwareDatetime, Field
from sqlalchemy import func, select

from app import assistance_service as assistance
from app import completeness_reports as detail_reports
from app import models as m
from app import reminder_service as reminders
from app import rule_service as rules
from app import statistics_service as statistics
from app.database import transaction
from app.errors import forbidden
from app.retake_advisor import AdviceRequest, advise
from app.retake_api import ActorDependency, csrf_documentation
from app.schemas import DTO, Role
from app.xlsx_export import detail_workbook, export_xlsx

PageNumber = Annotated[int, Query(ge=1, le=100000)]
PageSize = Annotated[int, Query(ge=1, le=100)]


class Question(DTO):
    question: Annotated[str, Field(min_length=2, max_length=300)]


def create_router(engine):
    router = APIRouter(prefix="/api/v1", tags=["智能辅助与管理"])
    write = [Depends(csrf_documentation)]

    @router.get("/validation-audits")
    def validation_audits(
        actor: ActorDependency,
        page: PageNumber = 1,
        size: PageSize = 20,
        outcome: Literal["PASSED", "REJECTED", "FAILED"] | None = None,
    ):
        from app.validation_audit import history

        with transaction(engine) as connection:
            return history(connection, actor, page, size, outcome)

    def roster_filters(
        actor: ActorDependency,
        department_id: Annotated[int | None, Query(alias="departmentId", ge=1)] = None,
        course_id: Annotated[int | None, Query(alias="courseId", ge=1)] = None,
        term: Annotated[str | None, Query(min_length=1, max_length=60)] = None,
        created_from: Annotated[AwareDatetime | None, Query(alias="createdFrom")] = None,
        created_to: Annotated[AwareDatetime | None, Query(alias="createdTo")] = None,
        source: Literal["DEFERRAL", "RETAKE"] | None = None,
        status: Annotated[str | None, Query(min_length=1, max_length=30)] = None,
        class_id: Annotated[int | None, Query(alias="classId", ge=1)] = None,
        class_name: Annotated[
            str | None, Query(alias="className", min_length=1, max_length=80)
        ] = None,
        student_number: Annotated[
            str | None, Query(alias="studentNumber", min_length=1, max_length=50)
        ] = None,
    ):
        return detail_reports.roster(
            engine,
            actor,
            department_id=department_id,
            course_id=course_id,
            term=term,
            created_from=created_from,
            created_to=created_to,
            source=source,
            status=status,
            class_id=class_id,
            class_name=class_name,
            student_number=student_number,
        )

    def rate_filters(
        actor: ActorDependency,
        department_id: Annotated[int | None, Query(alias="departmentId", ge=1)] = None,
        course_id: Annotated[int | None, Query(alias="courseId", ge=1)] = None,
        original_term: Annotated[
            str | None, Query(alias="originalTerm", min_length=1, max_length=60)
        ] = None,
        dimension: Literal["department", "course", "term"] = "department",
    ):
        return detail_reports.rates(
            engine,
            actor,
            department_id=department_id,
            course_id=course_id,
            original_term=original_term,
            dimension=dimension,
        )

    @router.get("/statistics/roster")
    def individual_roster(
        data: Annotated[dict, Depends(roster_filters)], page: PageNumber = 1, size: PageSize = 20
    ):
        return {
            **data,
            "items": data["items"][(page - 1) * size : page * size],
            "page": page,
            "size": size,
        }

    def workbook_response(data, filename, *, population=False):
        return Response(
            content=detail_workbook(data, population=population),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}.xlsx"',
                "Cache-Control": "no-store",
            },
        )

    @router.get("/statistics/roster.xlsx")
    def roster_xlsx(data: Annotated[dict, Depends(roster_filters)]):
        return workbook_response(data, "individual-roster")

    @router.get("/statistics/rates")
    def population_rates(data: Annotated[dict, Depends(rate_filters)]):
        return data

    @router.get("/statistics/rates.xlsx")
    def rates_xlsx(data: Annotated[dict, Depends(rate_filters)]):
        return workbook_response(data, "population-rates", population=True)

    @router.post("/assistance/retake-advice", dependencies=write)
    def retake_advice(body: AdviceRequest, request: Request, actor: ActorDependency):
        return advise(engine, request.app.state.settings, actor, body)

    @router.get("/rules")
    def current_rules(actor: ActorDependency):
        with transaction(engine) as connection:
            return rules.view(connection)

    @router.put("/rules", dependencies=write)
    def update_rules(body: rules.RuleWrite, actor: ActorDependency):
        return rules.save(engine, actor, body)

    @router.get("/rules/history")
    def rule_history(actor: ActorDependency, page: PageNumber = 1, size: PageSize = 20):
        with transaction(engine) as connection:
            return rules.history(connection, actor, page, size)

    @router.get("/reminders")
    def pending_reminders(actor: ActorDependency, page: PageNumber = 1, size: PageSize = 20):
        return reminders.own_pending(engine, actor, page, size)

    @router.get("/reminder-events")
    def reminder_events(actor: ActorDependency, page: PageNumber = 1, size: PageSize = 20):
        with transaction(engine) as connection:
            return reminders.events(connection, actor, page, size)

    @router.post("/reminder-runs", dependencies=write)
    def run_reminders(actor: ActorDependency):
        return reminders.scan(engine, actor)

    @router.get("/reminder-runs")
    def runs(request: Request, actor: ActorDependency, page: PageNumber = 1, size: PageSize = 20):
        if actor.role != Role.SCHOOL_ADMIN:
            raise forbidden()
        with transaction(engine) as connection:
            total = connection.scalar(select(func.count()).select_from(m.reminder_runs))
            rows = connection.execute(
                select(m.reminder_runs)
                .order_by(m.reminder_runs.c.id.desc())
                .limit(size)
                .offset((page - 1) * size)
            ).mappings()
            worker = request.app.state.reminder_worker
            return {
                "items": [
                    {
                        "id": r["id"],
                        "trigger": r["trigger"],
                        "ruleVersion": r["rule_version"],
                        "examined": r["examined"],
                        "sent": r["sent"],
                        "suppressed": r["suppressed"],
                        "enabled": r["enabled"],
                        "createdAt": r["created_at"],
                    }
                    for r in rows
                ],
                "total": total,
                "page": page,
                "size": size,
                "worker": worker.status()
                if worker
                else {
                    "running": False,
                    "intervalSeconds": None,
                    "lastAttempt": None,
                    "lastSuccess": None,
                    "lastError": None,
                },
            }

    @router.post("/assistance/questions", dependencies=write)
    def question(body: Question, actor: ActorDependency):
        return assistance.answer(engine, actor, body.question)

    @router.get("/assistance/logs")
    def logs(actor: ActorDependency, page: PageNumber = 1, size: PageSize = 20):
        with transaction(engine) as connection:
            return assistance.logs(connection, actor, page, size)

    @router.get("/statistics/meta")
    def statistics_meta(actor: ActorDependency):
        department_id = statistics.check_scope(actor, None)
        with transaction(engine) as connection:
            query = select(m.departments)
            if department_id:
                query = query.where(m.departments.c.id == department_id)
            return {
                "departments": [dict(row) for row in connection.execute(query).mappings()],
                "courses": [
                    dict(row)
                    for row in connection.execute(
                        select(m.courses.c.id, m.courses.c.name, m.courses.c.code)
                    ).mappings()
                ],
                "terms": sorted(
                    set(connection.scalars(select(m.offerings.c.term)))
                    | set(connection.scalars(select(m.academic_terms.c.name)))
                ),
            }

    def filters(
        actor: ActorDependency,
        department_id: Annotated[int | None, Query(alias="departmentId", ge=1)] = None,
        course_id: Annotated[int | None, Query(alias="courseId", ge=1)] = None,
        term: Annotated[str | None, Query(min_length=1, max_length=60)] = None,
        created_from: Annotated[AwareDatetime | None, Query(alias="createdFrom")] = None,
        created_to: Annotated[AwareDatetime | None, Query(alias="createdTo")] = None,
        dimension: Literal["department", "course", "term"] = "department",
    ):
        return statistics.report(
            engine,
            actor,
            department_id=department_id,
            course_id=course_id,
            term=term,
            created_from=created_from,
            created_to=created_to,
            dimension=dimension,
        )

    @router.get("/statistics")
    def report(data: Annotated[dict, Depends(filters)]):
        return data

    @router.get("/statistics/export")
    def export(data: Annotated[dict, Depends(filters)]):
        return Response(
            content=statistics.export_csv(data),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="retake-statistics.csv"',
                "Cache-Control": "no-store",
            },
        )

    @router.get("/statistics/export.xlsx")
    def workbook(data: Annotated[dict, Depends(filters)]):
        return Response(
            content=export_xlsx(data),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="retake-statistics.xlsx"',
                "Cache-Control": "no-store",
            },
        )

    return router
