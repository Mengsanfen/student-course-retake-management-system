"""Bounded, redacted predicate traces. Successful writes and audit commit atomically."""

import inspect
import logging
import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import wraps
from uuid import uuid4

import anyio
from sqlalchemy import func, select
from starlette.responses import JSONResponse

from app import models as m
from app.errors import BusinessError, forbidden

log = logging.getLogger(__name__)


@dataclass
class Trace:
    request_id: str = field(default_factory=lambda: str(uuid4()))
    actor: object = None
    action: str = ""
    checks: list = field(default_factory=list)
    rule_version: int | None = None
    active: bool = False
    persisted: bool = False
    status: int = 200


current: ContextVar[Trace | None] = ContextVar("validation_trace", default=None)


def check(code, passed, **facts):
    trace = current.get()
    if trace is not None and not trace.persisted:
        # Only callers' explicit numeric/boolean/enum facts; never bodies or exception messages.
        if len(trace.checks) >= 20000:
            raise BusinessError(422, "AUDIT_CAPACITY", "校验项超过演示容量，请缩小操作范围")
        trace.checks.append({"code": code, "passed": bool(passed), "facts": facts})
    return passed


def reject_if(code, condition):
    check(code, not bool(condition))
    return condition


def bind_actor(actor):
    trace = current.get()
    if trace:
        trace.actor = actor
        check("AUTHENTICATED", True)


def rule_version(version):
    trace = current.get()
    if trace:
        trace.rule_version = version


def insert_trace(connection, trace, status):
    connection.execute(
        m.validation_audits.insert().values(
            request_id=trace.request_id,
            actor_id=trace.actor.id if trace.actor else None,
            actor_role=trace.actor.role if trace.actor else None,
            department_id=trace.actor.department_id if trace.actor else None,
            action=trace.action,
            outcome="PASSED" if status < 400 else "REJECTED" if status < 500 else "FAILED",
            http_status=status,
            rule_version=trace.rule_version,
            checks=trace.checks,
            created_at=datetime.now(UTC),
        )
    )


def before_commit(connection):
    trace = current.get()
    if trace and trace.active and not trace.persisted:
        check("OPERATION_COMPLETED", True)
        insert_trace(connection, trace, trace.status)


def after_commit():
    trace = current.get()
    if trace and trace.active:
        trace.persisted = True


def persist(engine, trace, status):
    if trace.persisted:
        return
    # Independent transaction AFTER the failed business transaction has rolled back.
    with engine.begin() as connection:
        insert_trace(connection, trace, status)
    trace.persisted = True


def unavailable():
    return BusinessError(503, "AUDIT_UNAVAILABLE", "审计暂不可用，操作未完成，请稍后重试")


def audited(action, *, status=200):
    def decorate(fn):
        signature = inspect.signature(fn)

        @wraps(fn)
        def run(*args, **kwargs):
            values = signature.bind(*args, **kwargs).arguments
            engine = values["engine"]
            trace = current.get()
            token = None
            if trace is None:
                trace = Trace()
                token = current.set(trace)
            created = (
                action
                in {
                    "services.upload",
                    "services.submit",
                    "retake_service.submit",
                    "retake_service.create_class",
                    "retake_service.enroll",
                }
                or action == "master_data.save"
                and values.get("record_id") is None
            )
            trace.action, trace.status = action, 201 if created else status
            trace.actor = values.get("actor")
            check("DTO_ACCEPTED", True)
            targets = {
                key: values[key]
                for key in ("application_id", "class_id", "record_id", "uid")
                if key in values
            }
            body = values.get("body")
            for key in (
                "enrollment_id",
                "term_id",
                "application_id",
                "class_id",
                "expected_version",
            ):
                if body is not None and hasattr(body, key):
                    targets[key] = getattr(body, key)
            if targets:
                check("REQUEST_TARGET", True, **targets)
            trace.active = True
            try:
                result = fn(*args, **kwargs)
                trace.active = False
                persist(engine, trace, trace.status)
                return result
            except BaseException as exc:
                trace.active = False
                status_code = exc.status if isinstance(exc, BusinessError) else 500
                check(
                    "OPERATION_COMPLETED",
                    False,
                    errorCode=exc.code if isinstance(exc, BusinessError) else "INTERNAL_ERROR",
                )
                try:
                    persist(engine, trace, status_code)
                except Exception:
                    log.error("Audit storage unavailable for request %s", trace.request_id)
                    raise unavailable() from None
                raise
            finally:
                trace.active = False
                if token is not None:
                    current.reset(token)

        return run

    return decorate


class ValidationAuditMiddleware:
    def __init__(self, app, engine):
        self.app, self.engine = app, engine

    async def __call__(self, scope, receive, send):
        path, method = scope.get("path", ""), scope.get("method", "")
        if (
            scope["type"] != "http"
            or not path.startswith("/api/v1/")
            or (
                method not in {"POST", "PUT", "PATCH", "DELETE"} and not path.endswith("/conflicts")
            )
            or path.startswith("/api/v1/auth/")
        ):
            return await self.app(scope, receive, send)
        # Route template, no arbitrary URLs, query strings or user-controlled path fragments.
        safe = re.sub(r"/\d+(?=/|$)", "/{id}", path)
        if not re.fullmatch(r"/api/v1/[a-z/{}/-]+", safe):
            safe = "/api/v1/unknown"
        trace = Trace(action=f"{method} {safe}"[:100])
        token = current.set(trace)
        blocked = False

        async def audited_send(message):
            nonlocal blocked
            if message["type"] == "http.response.start":
                status = message["status"]
                if not trace.persisted:
                    check("HTTP_ACCEPTED", status < 400, status=status)
                    try:
                        await anyio.to_thread.run_sync(persist, self.engine, trace, status)
                    except Exception:
                        blocked = True
                        log.error("Request audit unavailable: %s", trace.request_id)
                        await JSONResponse(
                            status_code=503,
                            content={
                                "code": "AUDIT_UNAVAILABLE",
                                "message": "审计暂不可用，请稍后重试",
                            },
                        )(scope, receive, send)
                        return
                message.setdefault("headers", []).append(
                    (b"x-request-id", trace.request_id.encode())
                )
            if not blocked:
                await send(message)

        try:
            await self.app(scope, receive, audited_send)
        except Exception:
            if not trace.persisted:
                check("UNHANDLED_FAILURE", False)
                try:
                    await anyio.to_thread.run_sync(persist, self.engine, trace, 500)
                except Exception:
                    log.error("Failure audit unavailable: %s", trace.request_id)
            raise
        finally:
            current.reset(token)


def history(connection, actor, page, size, outcome=None):
    if actor.role not in ("SCHOOL_ADMIN", "DEPARTMENT_ADMIN"):
        raise forbidden()
    query = select(m.validation_audits)
    if actor.role == "DEPARTMENT_ADMIN":
        query = query.where(m.validation_audits.c.department_id == actor.department_id)
    if outcome:
        query = query.where(m.validation_audits.c.outcome == outcome)
    total = connection.scalar(select(func.count()).select_from(query.subquery()))
    rows = connection.execute(
        query.order_by(m.validation_audits.c.id.desc()).limit(size).offset((page - 1) * size)
    ).mappings()
    return {"items": [dict(r) for r in rows], "total": total, "page": page, "size": size}
