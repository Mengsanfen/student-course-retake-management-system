from datetime import timedelta
from typing import Annotated

from pydantic import AwareDatetime, Field, model_validator
from sqlalchemy import func, select, update

from app import models as m
from app.database import transaction
from app.errors import BusinessError, conflict, forbidden, invalid
from app.schemas import DTO, Role
from app.security import utcnow
from app.validation_audit import audited, reject_if


class Rules(DTO):
    model_config = {
        "extra": "forbid",
        "populate_by_name": True,
        "alias_generator": DTO.model_config["alias_generator"],
    }
    deferral_advance_hours: Annotated[int, Field(ge=0, le=720)] = 0
    retake_opens_at: AwareDatetime | None = None
    retake_closes_at: AwareDatetime | None = None
    review_timeout_hours: Annotated[int, Field(ge=1, le=8760)] = 48
    arrangement_timeout_hours: Annotated[int, Field(ge=1, le=8760)] = 72
    selection_timeout_hours: Annotated[int, Field(ge=1, le=8760)] = 72
    grade_timeout_days: Annotated[int, Field(ge=1, le=365)] = 30
    archive_timeout_hours: Annotated[int, Field(ge=1, le=8760)] = 72
    reminder_repeat_hours: Annotated[int, Field(ge=1, le=168)] = 24
    warning_multiplier: Annotated[int, Field(ge=2, le=24)] = 2
    critical_multiplier: Annotated[int, Field(ge=3, le=48)] = 3
    reminders_enabled: bool = True
    assistance_enabled: bool = True

    @model_validator(mode="after")
    def window(self):
        if self.critical_multiplier <= self.warning_multiplier:
            raise ValueError("Critical multiplier must exceed warning multiplier")
        if (self.retake_opens_at is None) != (self.retake_closes_at is None):
            raise ValueError("Retake window requires both endpoints or neither")
        if self.retake_opens_at and self.retake_opens_at >= self.retake_closes_at:
            raise ValueError("Retake window must be ordered")
        return self


class RuleWrite(DTO):
    expected_version: Annotated[int, Field(ge=1)]
    rules: Rules
    reason: Annotated[str, Field(min_length=2, max_length=500)]

    @model_validator(mode="after")
    def full_replacement(self):
        if self.rules.model_fields_set != set(Rules.model_fields):
            raise ValueError("All rule fields are required for replacement")
        return self


def ensure_rules(connection):
    if connection.scalar(select(m.rule_settings.c.id).where(m.rule_settings.c.id == 1)):
        return
    values = Rules().model_dump(mode="json", by_alias=True)
    now = utcnow()
    connection.execute(
        m.rule_settings.insert().values(id=1, version=1, rules=values, updated_at=now)
    )
    connection.execute(
        m.rule_revisions.insert().values(
            version=1, rules=values, reason="系统演示规则初始化", created_at=now
        )
    )


def load_rules(connection, *, lock=False):
    query = select(m.rule_settings).where(m.rule_settings.c.id == 1)
    if lock:
        query = query.with_for_update()
    row = connection.execute(query).mappings().first()
    if reject_if("load_rules: row is None", (row is None)):
        raise BusinessError(503, "RULES_UNAVAILABLE", "规则尚未初始化，请联系教务")
    try:
        from app.validation_audit import rule_version

        rule_version(row["version"])
        return row, Rules.model_validate(row["rules"])
    except ValueError as exc:
        raise BusinessError(503, "RULES_UNAVAILABLE", "规则配置不可用，请联系教务") from exc


def view(connection):
    row, rules = load_rules(connection)
    operator = (
        connection.scalar(select(m.users.c.display_name).where(m.users.c.id == row["updated_by"]))
        if row["updated_by"]
        else "系统初始化"
    )
    return {
        "version": row["version"],
        "rules": rules.model_dump(by_alias=True, mode="json"),
        "updatedAt": row["updated_at"],
        "operatorName": operator,
    }


@audited("rule_service.save")
def save(engine, actor, body):
    if reject_if("save: actor.role != Role.SCHOOL_ADMIN", (actor.role != Role.SCHOOL_ADMIN)):
        raise forbidden()
    reason = body.reason.strip()
    if reject_if("save: len(reason) < 2", (len(reason) < 2)):
        raise invalid("规则修改原因至少2字")
    with transaction(engine, write=True) as connection:
        row, current = load_rules(connection, lock=True)
        if reject_if(
            'save: row["version"] != body.expected_version',
            (row["version"] != body.expected_version),
        ):
            raise conflict("规则版本已更新，请重新加载后核对")
        if reject_if("save: body.rules == current", (body.rules == current)):
            raise conflict("规则未发生变化")
        now, version = utcnow(), row["version"] + 1
        values = body.rules.model_dump(by_alias=True, mode="json")
        connection.execute(
            update(m.rule_settings)
            .where(m.rule_settings.c.id == 1)
            .values(version=version, rules=values, updated_by=actor.id, updated_at=now)
        )
        connection.execute(
            m.rule_revisions.insert().values(
                version=version, rules=values, reason=reason, operator_id=actor.id, created_at=now
            )
        )
        return view(connection)


def history(connection, actor, page, size):
    if reject_if("history: actor.role != Role.SCHOOL_ADMIN", (actor.role != Role.SCHOOL_ADMIN)):
        raise forbidden()
    total = connection.scalar(select(func.count()).select_from(m.rule_revisions))
    rows = connection.execute(
        select(m.rule_revisions, m.users.c.display_name.label("operator_name"))
        .outerjoin(m.users, m.users.c.id == m.rule_revisions.c.operator_id)
        .order_by(m.rule_revisions.c.version.desc())
        .limit(size)
        .offset((page - 1) * size)
    ).mappings()
    return {
        "items": [
            {
                "version": r["version"],
                "rules": r["rules"],
                "reason": r["reason"],
                "operatorName": r["operator_name"] or "系统初始化",
                "createdAt": r["created_at"],
            }
            for r in rows
        ],
        "page": page,
        "size": size,
        "total": total,
    }


def require_deferral_window(connection, exam_at, now):
    _, rules = load_rules(connection)
    if reject_if(
        "require_deferral_window: now >= exam_at - timedelta(hours=rules.deferral_advance_hours)",
        (now >= exam_at - timedelta(hours=rules.deferral_advance_hours)),
    ):
        raise invalid(f"已超过缓考申请期限（须提前{rules.deferral_advance_hours}小时）")


def require_retake_window(connection, now):
    _, rules = load_rules(connection)
    if reject_if(
        "require_retake_window: rules.retake_opens_at and not (rules.retake_opens_at <= now < rules.retake_closes_at)",
        (rules.retake_opens_at and not (rules.retake_opens_at <= now < rules.retake_closes_at)),
    ):
        raise invalid("当前不在重修申请开放时间内，请查看规则说明")
