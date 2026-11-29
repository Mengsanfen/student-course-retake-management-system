from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import AwareDatetime, Field
from sqlalchemy import func, select

from app import assistance_service as assistance
from app import models as m
from app import reminder_service as reminders
from app import rule_service as rules
from app import statistics_service as statistics
from app.database import transaction
from app.errors import forbidden
from app.retake_api import ActorDependency, csrf_documentation
from app.schemas import DTO, Role

PageNumber = Annotated[int, Query(ge=1, le=100000)]
PageSize = Annotated[int, Query(ge=1, le=100)]


class Question(DTO):
    question: Annotated[str, Field(min_length=2, max_length=300)]


def create_router(engine):
    router = APIRouter(prefix="/api/v1", tags=["智能辅助与管理"])
    write = [Depends(csrf_documentation)]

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

    return router
