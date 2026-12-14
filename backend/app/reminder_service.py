import asyncio
import logging
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select, update

from app import models as m
from app import repository as dr
from app import retake_repository as rr
from app.database import transaction
from app.errors import forbidden, invalid
from app.rule_service import load_rules
from app.schemas import Role
from app.security import utcnow
from app.validation_audit import audited, check, reject_if

log = logging.getLogger(__name__)
STAGES = {
    "TEACHER_REVIEW": "教师审核",
    "DEPARTMENT_REVIEW": "院系审核",
    "SCHOOL_REVIEW": "校教务审核",
    "APPROVED": "安排/选课",
    "ENROLLED": "成绩录入",
    "GRADED": "确认归档",
}


def pending(connection, rules, now):
    users = list(
        connection.execute(
            select(m.users.c.id, m.users.c.role, m.users.c.department_id).where(
                m.users.c.is_enabled.is_(True)
            )
        ).mappings()
    )
    due = []
    sources = [
        (
            "DEFERRAL",
            dr.application_select.where(
                m.applications.c.status.in_(
                    ["TEACHER_REVIEW", "DEPARTMENT_REVIEW", "SCHOOL_REVIEW", "APPROVED"]
                )
            ),
        ),
        (
            "RETAKE",
            rr.application_select.where(
                m.retakes.c.status.in_(
                    ["DEPARTMENT_REVIEW", "SCHOOL_REVIEW", "APPROVED", "ENROLLED", "GRADED"]
                )
            ),
        ),
    ]
    for source, query in sources:
        rows = list(connection.execute(query.limit(10001)).mappings())
        if reject_if("pending: len(rows) > 10000", (len(rows) > 10000)):
            raise invalid("待办超过演示巡检容量，请联系管理员分批处理")
        for row in rows:
            stage = row["status"]
            threshold = rules.review_timeout_hours
            target_role, target_id = None, None
            if stage == "TEACHER_REVIEW":
                target_id = row["teacher_id"]
            elif stage == "DEPARTMENT_REVIEW":
                target_role = Role.DEPARTMENT_ADMIN
            elif stage == "SCHOOL_REVIEW":
                target_role = Role.SCHOOL_ADMIN
            elif stage == "APPROVED" and source == "DEFERRAL":
                target_role, threshold = Role.SCHOOL_ADMIN, rules.arrangement_timeout_hours
            elif stage == "APPROVED":
                target_id, threshold = row["student_id"], rules.selection_timeout_hours
            elif stage == "ENROLLED":
                target_id, threshold = row["teacher_id"], rules.grade_timeout_days * 24
            elif stage == "GRADED":
                target_role, threshold = Role.SCHOOL_ADMIN, rules.archive_timeout_hours
            age = max(0, (now - row["updated_at"]).total_seconds() / 3600)
            check(
                "STAGE_WITHIN_TIMEOUT",
                age < threshold,
                source=source,
                applicationId=row["id"],
                stage=stage,
                ageHours=round(age, 8),
                thresholdHours=threshold,
                warningMultiplier=rules.warning_multiplier,
                criticalMultiplier=rules.critical_multiplier,
            )
            if age < threshold:
                continue
            level = (
                3
                if age >= threshold * rules.critical_multiplier
                else 2
                if age >= threshold * rules.warning_multiplier
                else 1
            )
            for user in users:
                primary = user["id"] == target_id or bool(
                    target_role
                    and user["role"] == target_role
                    and (
                        target_role != Role.DEPARTMENT_ADMIN
                        or user["department_id"] == row["department_id"]
                    )
                )
                escalated = bool(
                    level >= 2
                    and user["role"] == Role.DEPARTMENT_ADMIN
                    and user["department_id"] == row["department_id"]
                    or level >= 3
                    and user["role"] == Role.SCHOOL_ADMIN
                )
                if not primary and not escalated:
                    continue
                due.append(
                    dict(
                        source=source,
                        applicationId=row["id"],
                        stage=stage,
                        stageLabel="缓考安排"
                        if source == "DEFERRAL" and stage == "APPROVED"
                        else "重修选课"
                        if stage == "APPROVED"
                        else STAGES[stage],
                        stageStartedAt=row["updated_at"],
                        ageHours=round(age, 2),
                        thresholdHours=threshold,
                        warningLevel=level,
                        isEscalated=not primary,
                        recipientId=user["id"],
                        studentName=row["student_name"],
                        courseName=row["course_name"],
                    )
                )
    return due


def own_pending(engine, actor, page, size):
    with transaction(engine) as connection:
        row, rules = load_rules(connection)
        due = [
            item for item in pending(connection, rules, utcnow()) if item["recipientId"] == actor.id
        ]
        due.sort(
            key=lambda x: (-x["warningLevel"], -x["ageHours"], x["source"], x["applicationId"])
        )
        return {
            "items": due[(page - 1) * size : page * size],
            "total": len(due),
            "page": page,
            "size": size,
            "ruleVersion": row["version"],
            "enabled": rules.reminders_enabled,
            "basis": "按当前节点更新时间计时；待录分从选课起算，属于演示提醒阈值。",
        }


@audited("reminder_service.scan")
def scan(engine, actor=None, *, now=None):
    if reject_if(
        "scan: actor is not None and actor.role != Role.SCHOOL_ADMIN",
        (actor is not None and actor.role != Role.SCHOOL_ADMIN),
    ):
        raise forbidden()
    now = now or utcnow()
    with transaction(engine, write=True) as connection:
        row, rules = load_rules(connection, lock=True)
        due = pending(connection, rules, now) if rules.reminders_enabled else []
        sent = suppressed = 0
        for item in due:
            condition = (
                (m.reminder_deliveries.c.source == item["source"])
                & (m.reminder_deliveries.c.application_id == item["applicationId"])
                & (m.reminder_deliveries.c.stage == item["stage"])
                & (m.reminder_deliveries.c.stage_started_at == item["stageStartedAt"])
                & (m.reminder_deliveries.c.recipient_id == item["recipientId"])
            )
            existing = (
                connection.execute(select(m.reminder_deliveries).where(condition))
                .mappings()
                .first()
            )
            if (
                existing
                and item["warningLevel"] <= existing["last_level"]
                and now < existing["last_sent_at"] + timedelta(hours=rules.reminder_repeat_hours)
            ):
                suppressed += 1
                check(
                    "REMINDER_DEDUP",
                    True,
                    source=item["source"],
                    applicationId=item["applicationId"],
                    recipientId=item["recipientId"],
                    level=item["warningLevel"],
                    suppressed=True,
                )
                continue
            check(
                "REMINDER_DELIVERY",
                True,
                source=item["source"],
                applicationId=item["applicationId"],
                recipientId=item["recipientId"],
                level=item["warningLevel"],
                ageHours=item["ageHours"],
                thresholdHours=item["thresholdHours"],
                escalated=item["isEscalated"],
            )
            label = {1: "超时提醒", 2: "超时预警", 3: "严重超时"}[item["warningLevel"]]
            content = f"巡检时《{item['courseName']}》申请 #{item['applicationId']}在{item['stageLabel']}节点已等待{item['ageHours']:.1f}小时，演示阈值{item['thresholdHours']}小时。请核对最新状态后处理。"
            notice_id = connection.execute(
                m.notifications.insert().values(
                    recipient_id=item["recipientId"],
                    title=f"{label}：{item['stageLabel']}",
                    content=content,
                    category="TODO" if item["warningLevel"] == 1 else "ALERT",
                    priority=item["warningLevel"],
                    warning_level=item["warningLevel"],
                    application_id=item["applicationId"] if item["source"] == "DEFERRAL" else None,
                    retake_application_id=item["applicationId"]
                    if item["source"] == "RETAKE"
                    else None,
                    is_read=False,
                    created_at=now,
                )
            ).inserted_primary_key[0]
            if existing:
                delivery_id = existing["id"]
                connection.execute(
                    update(m.reminder_deliveries)
                    .where(m.reminder_deliveries.c.id == delivery_id)
                    .values(
                        last_sent_at=now,
                        delivery_count=existing["delivery_count"] + 1,
                        last_level=max(existing["last_level"], item["warningLevel"]),
                    )
                )
            else:
                delivery_id = connection.execute(
                    m.reminder_deliveries.insert().values(
                        source=item["source"],
                        application_id=item["applicationId"],
                        stage=item["stage"],
                        stage_started_at=item["stageStartedAt"],
                        recipient_id=item["recipientId"],
                        last_sent_at=now,
                        delivery_count=1,
                        last_level=item["warningLevel"],
                    )
                ).inserted_primary_key[0]
            connection.execute(
                m.reminder_events.insert().values(
                    delivery_id=delivery_id,
                    notice_id=notice_id,
                    rule_version=row["version"],
                    age_hours=Decimal(str(item["ageHours"])),
                    threshold_hours=item["thresholdHours"],
                    warning_level=item["warningLevel"],
                    is_escalated=item["isEscalated"],
                    created_at=now,
                )
            )
            sent += 1
        result = dict(
            trigger="MANUAL" if actor else "AUTO",
            operator_id=actor.id if actor else None,
            rule_version=row["version"],
            examined=len(due),
            sent=sent,
            suppressed=suppressed,
            enabled=rules.reminders_enabled,
            created_at=now,
        )
        run_id = connection.execute(m.reminder_runs.insert().values(**result)).inserted_primary_key[
            0
        ]
        return {
            "id": run_id,
            "examined": len(due),
            "sent": sent,
            "suppressed": suppressed,
            "enabled": rules.reminders_enabled,
            "ruleVersion": row["version"],
            "createdAt": now,
        }


def events(connection, actor, page, size):
    condition = m.reminder_deliveries.c.recipient_id == actor.id
    if actor.role == Role.SCHOOL_ADMIN:
        from sqlalchemy import true

        condition = true()
    source = m.reminder_events.join(m.reminder_deliveries).join(
        m.users, m.users.c.id == m.reminder_deliveries.c.recipient_id
    )
    total = connection.scalar(select(func.count()).select_from(source).where(condition))
    rows = connection.execute(
        select(
            m.reminder_events,
            m.reminder_deliveries.c.source,
            m.reminder_deliveries.c.application_id,
            m.reminder_deliveries.c.stage,
            m.users.c.display_name.label("recipient_name"),
        )
        .select_from(source)
        .where(condition)
        .order_by(m.reminder_events.c.id.desc())
        .limit(size)
        .offset((page - 1) * size)
    ).mappings()
    return {
        "items": [
            {
                "id": r["id"],
                "source": r["source"],
                "applicationId": r["application_id"],
                "stage": r["stage"],
                "recipientName": r["recipient_name"],
                "ageHours": float(r["age_hours"]),
                "thresholdHours": r["threshold_hours"],
                "warningLevel": r["warning_level"],
                "isEscalated": r["is_escalated"],
                "ruleVersion": r["rule_version"],
                "createdAt": r["created_at"],
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


class ReminderWorker:
    def __init__(self, engine, interval):
        self.engine, self.interval = engine, interval
        self.stop_event = asyncio.Event()
        self.last_attempt = self.last_success = None
        self.last_error = None
        self.task = None

    async def run(self):
        while not self.stop_event.is_set():
            self.last_attempt = utcnow()
            try:
                await asyncio.to_thread(scan, self.engine)
                self.last_success, self.last_error = utcnow(), None
            except Exception as exc:
                self.last_error = "巡检暂不可用，下一周期重试；基础业务不依赖巡检成功。"
                log.warning("Reminder scan failed (%s); retry next interval", type(exc).__name__)
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=self.interval)
            except TimeoutError:
                pass

    def start(self):
        self.task = asyncio.create_task(self.run())

    async def close(self):
        self.stop_event.set()
        if self.task:
            await self.task

    def status(self):
        return {
            "running": self.task is not None and not self.task.done(),
            "intervalSeconds": self.interval,
            "lastAttempt": self.last_attempt,
            "lastSuccess": self.last_success,
            "lastError": self.last_error,
        }
