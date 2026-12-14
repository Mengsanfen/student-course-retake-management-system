"""Explainable personal retake advisor. Advice never reserves seats or mutates business data."""

import logging
from typing import Annotated

from pydantic import ConfigDict, Field, PositiveInt, StrictBool
from sqlalchemy import select

from app import advisor_model
from app import models as m
from app import retake_repository as repo
from app.assistance_service import log_result
from app.database import transaction
from app.errors import forbidden, invalid, missing
from app.retake_service import student_conflicts
from app.rule_service import load_rules
from app.schemas import DTO, Role
from app.security import utcnow
from app.validation_audit import audited, check, reject_if

VERSION = "retake-advisor-v1"
log = logging.getLogger(__name__)


class AdviceRequest(DTO):
    model_config = ConfigDict(
        extra="forbid", alias_generator=DTO.model_config["alias_generator"], populate_by_name=True
    )
    enrollment_id: PositiveInt
    term_id: PositiveInt
    preferred_weekdays: Annotated[
        list[Annotated[int, Field(strict=True, ge=1, le=7)]], Field(max_length=7)
    ] = []
    avoid_periods: Annotated[
        list[Annotated[int, Field(strict=True, ge=1, le=12)]], Field(max_length=12)
    ] = []
    question: Annotated[str, Field(max_length=200)] = ""
    use_model: StrictBool = False


@audited("retake_advisor.advise")
def advise(engine, settings, actor, body):
    if reject_if("advise: actor.role != Role.STUDENT", (actor.role != Role.STUDENT)):
        raise forbidden()
    now = utcnow()
    with transaction(engine) as connection:
        row, rules = load_rules(connection)
        version = row["version"]
        record = (
            connection.execute(
                select(
                    m.enrollments,
                    m.offerings.c.course_id,
                    m.courses.c.name,
                    m.courses.c.is_enabled.label("course_enabled"),
                )
                .select_from(m.enrollments.join(m.offerings).join(m.courses))
                .where(m.enrollments.c.id == body.enrollment_id)
            )
            .mappings()
            .first()
        )
        if reject_if("advise: record is None", (record is None)):
            raise missing()
        if reject_if(
            'advise: record["student_id"] != actor.id', (record["student_id"] != actor.id)
        ):
            raise forbidden()
        term = (
            connection.execute(
                select(m.academic_terms).where(m.academic_terms.c.id == body.term_id)
            )
            .mappings()
            .first()
        )
        if reject_if("advise: term is None", (term is None)):
            raise missing()
        check("ADVISOR_ENABLED", rules.assistance_enabled)
        if not rules.assistance_enabled:
            return {
                "outcome": "DISABLED",
                "candidates": [],
                "recommendedClassId": None,
                "ruleVersion": version,
                "algorithmVersion": VERSION,
                "notice": "辅助已暂停，仍可通过重修申请与选课页面办理。",
            }
        active = (
            connection.execute(
                select(m.retakes.c.id, m.retakes.c.status).where(
                    m.retakes.c.student_id == actor.id,
                    m.retakes.c.course_id == record["course_id"],
                    m.retakes.c.term_id == body.term_id,
                    m.retakes.c.is_active.is_(True),
                )
            )
            .mappings()
            .first()
        )
        blockers = []
        check("ADVISOR_FAILED_COURSE", record["score"] is not None and record["score"] < 60)
        check("ADVISOR_COURSE_ENABLED", bool(record["course_enabled"]))
        check("ADVISOR_TERM_ENABLED", bool(term["is_enabled"]))
        check(
            "ADVISOR_WINDOW",
            not rules.retake_opens_at or rules.retake_opens_at <= now < rules.retake_closes_at,
        )
        check("ADVISOR_NO_DUPLICATE", active is None)
        if record["score"] is None or record["score"] >= 60:
            blockers.append("仅已有不及格成绩（低于60分）的本人课程可新增重修申请")
        if not record["course_enabled"] or not term["is_enabled"]:
            blockers.append("课程或目标学期已停用，不能新增申请；已有流程可继续办理")
        if rules.retake_opens_at and not (rules.retake_opens_at <= now < rules.retake_closes_at):
            blockers.append("当前不在重修申请开放窗口；已有通过的申请仍可选课")
        if active:
            blockers.append(f"同课程同学期已有有效申请 #{active['id']}，无需重复申请")
        targets = repo.classes(
            connection,
            (m.retake_classes.c.course_id == record["course_id"])
            & (m.retake_classes.c.term_id == body.term_id),
            limit=101,
        )
        if reject_if("advise: len(targets) > 100", (len(targets) > 100)):
            raise invalid("候选班级超过100个，请联系教务分批核对")
        snapshots = [(target, student_conflicts(connection, actor, target)) for target in targets]

    weekdays = sorted(set(body.preferred_weekdays))
    periods = sorted(set(body.avoid_periods))
    model_status = "NOT_REQUESTED"
    if body.use_model and body.question.strip():
        try:
            extracted = advisor_model.extract_preferences(settings, body.question.strip())
            if extracted is None:
                model_status = "NOT_CONFIGURED"
            else:
                # Explicit form fields take precedence over model interpretation.
                weekdays = weekdays or sorted(set(extracted.preferredWeekdays))
                periods = periods or sorted(set(extracted.avoidPeriods))
                model_status = "USED"
        except Exception as exc:
            log.warning("Advisor model unavailable (%s)", type(exc).__name__)
            model_status = "FALLBACK"
    candidates = []
    approved = active is not None and active["status"] == "APPROVED"
    for target, conflicts in snapshots:
        reasons = []
        if target.status != "OPEN":
            reasons.append("班级已暂停选课")
        remaining = max(0, target.capacity - target.enrolled_count)
        if not remaining:
            reasons.append("班级已满员")
        if conflicts:
            reasons.append("与本人在修或已选重修课程存在时间冲突")
        mismatches = sum(s.weekday not in weekdays for s in target.slots) if weekdays else 0
        avoided = sum(
            sum(s.start_period <= p <= s.end_period for p in periods) for s in target.slots
        )
        candidates.append(
            {
                "class": target.model_dump(by_alias=True, mode="json"),
                "feasible": not reasons,
                "selectable": approved and not reasons,
                "remainingSeats": remaining,
                "reasons": reasons,
                "conflicts": [c.model_dump(by_alias=True, mode="json") for c in conflicts],
                "preferenceMisses": mismatches,
                "avoidedPeriodHits": avoided,
                "explanation": f"偏好星期未满足{mismatches}个时段；需避开节次命中{avoided}次；剩余{remaining}席。",
            }
        )
    candidates.sort(
        key=lambda c: (
            not c["feasible"],
            c["preferenceMisses"],
            c["avoidedPeriodHits"],
            -c["remainingSeats"],
            c["class"]["id"],
        )
    )
    best = next((c for c in candidates if c["feasible"]), None)
    outcome = "READY" if best else "NO_FEASIBLE_CLASS"
    if active:
        step = (
            "前往重修开班与选课页面，重新检测后确认选课。"
            if approved
            else "查看现有申请进度，当前不处于待选课状态。"
        )
    else:
        step = (
            "先提交重修申请，院系和校教务通过后才可选课。"
            if not blockers
            else "请先处理申请资格问题或联系教务。"
        )
    check(
        "ADVISOR_ELIGIBILITY",
        not blockers,
        enrollmentId=body.enrollment_id,
        termId=body.term_id,
        blockerCount=len(blockers),
        canSelect=approved,
    )
    for candidate in candidates:
        check(
            "ADVISOR_CANDIDATE",
            candidate["feasible"],
            classId=candidate["class"]["id"],
            remainingSeats=candidate["remainingSeats"],
            preferenceMisses=candidate["preferenceMisses"],
            avoidedPeriodHits=candidate["avoidedPeriodHits"],
            conflictCount=len(candidate["conflicts"]),
            classStatus=candidate["class"]["status"],
            selectable=candidate["selectable"],
        )
    check(
        "ADVISOR_RANKING",
        True,
        algorithmVersion=VERSION,
        recommendedClassId=best["class"]["id"] if best else None,
        orderedClassIds=[c["class"]["id"] for c in candidates],
        preferredWeekdays=weekdays,
        avoidPeriods=periods,
        modelStatus=model_status,
    )
    log_result(engine, actor, "retake-advice", outcome, version, knowledge_version=VERSION)
    return {
        "outcome": outcome,
        "mode": "MODEL_PREFERENCES" if model_status == "USED" else "RULE_BASED",
        "modelStatus": model_status,
        "algorithmVersion": VERSION,
        "ruleVersion": version,
        "generatedAt": now,
        "courseName": record["name"],
        "term": term["name"],
        "canApply": not blockers,
        "canSelect": approved,
        "existingApplication": dict(active) if active else None,
        "eligibilityReasons": blockers,
        "nextStep": step,
        "preferences": {"preferredWeekdays": weekdays, "avoidPeriods": periods},
        "candidates": candidates,
        "recommendedClassId": best["class"]["id"] if best else None,
        "basis": [
            "冲突沿用正式选课的星期、周次和节次交集规则；先排除暂停、满员和冲突班级。",
            "可行班级依次按星期偏好未满足数、避开节次命中数升序，再按剩余席位降序及班级ID升序排列。",
            "时间偏好是软排序，可能不能全部满足；不预测成绩或教师教学质量。",
        ],
        "notice": "当前数据快照，仅供选课规划，不占用名额、不代办申请。最终提交会重新校验。模型仅解析你输入的偏好，不接收个人成绩、课表或证明材料。",
    }
