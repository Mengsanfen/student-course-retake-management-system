import logging

from sqlalchemy import func, select

from app import models as m
from app.database import transaction
from app.errors import forbidden
from app.rule_service import load_rules
from app.schemas import Role
from app.security import utcnow

log = logging.getLogger(__name__)
KNOWLEDGE_VERSION = "demo-guide-2026-11-v2"


def articles(rules):
    return [
        dict(
            id="DEF-01",
            title="缓考申请与期限",
            keywords=["缓考", "期限", "截止", "提前"],
            content=f"学生选择本人未出分课程，须在考试开始前至少{rules.deferral_advance_hours}小时提交缓考，填写10–1000字理由并上传证明。之后依次由任课教师、学生所属院系教务和校教务审核。",
            section="需求DEF-01/DEF-02、FLOW-01及当前规则",
        ),
        dict(
            id="MATERIAL-01",
            title="证明材料与访问",
            keywords=["材料", "上传", "证明", "文件"],
            content="证明材料支持PDF、PNG、JPEG，上限5 MiB，文件内容须与扩展名匹配。材料仅本人及有权限的审核人员可读，不能从此助手查询或读取证明内容。",
            section="需求DEF-01及AUTH-02",
        ),
        dict(
            id="RET-01",
            title="重修资格与审核",
            keywords=["重修", "不及格", "资格", "申请窗口"],
            content="已有本人课程不及格成绩（低于60分）才可申请重修。同一学生、课程和目标学期仅一份有效申请，驳回后可重提；院系和校教务依次审核。"
            + (
                f"当前重修窗口为{rules.retake_opens_at.isoformat()}至{rules.retake_closes_at.isoformat()}（含开始、不含结束）。"
                if rules.retake_opens_at
                else "当前演示未限定重修开放窗口。"
            ),
            section="需求RET-01/RET-02及当前规则",
        ),
        dict(
            id="CONFLICT-01",
            title="选课冲突与名额",
            keywords=["冲突", "选课", "班级", "名额", "课表"],
            content="重修审核通过后选择相同课程与学期的开放班级。系统检查余量和在修/重修课表：星期相同、周次和节次均相交时为冲突，并展示依据与可用备选；最终选课再次在事务内校验。",
            section="需求CLASS-01/CONFLICT-01",
        ),
        dict(
            id="EXAM-01",
            title="缓考考试安排",
            keywords=["安排", "考试时间", "教室", "调整"],
            content="校教务为已通过缓考发布具体时间、教室和30–240分钟时长，检查学生、任课教师和教室的考试冲突。考试开始后不能调整。时间按北京时间展示，调整有版本历史并通知师生。原考试演示按120分钟。",
            section="需求EXAM-01与M3演示制度",
        ),
        dict(
            id="GRADE-01",
            title="重修成绩与归档",
            keywords=["成绩", "归档", "录分", "分数", "更正", "零分"],
            content="仅本重修班授课教师录入0–100分，最多2位小数；归档前可说明更正并保留前后值与版本。校教务核对最新版本后归档，学生此后可见正式成绩。原成绩分别保留，归档后锁定；当前无归档后更正审批。",
            section="需求GRADE-01与M3演示制度",
        ),
        dict(
            id="ALERT-01",
            title="提醒阈值与待办",
            keywords=["提醒", "超时", "待办", "催办"],
            content=f"当前审核提醒{rules.review_timeout_hours}小时，待安排{rules.arrangement_timeout_hours}小时，待选课{rules.selection_timeout_hours}小时，选课后待录分{rules.grade_timeout_days}天，待归档{rules.archive_timeout_hours}小时。达到阈值为一级提醒，达到{rules.warning_multiplier}倍为二级预警并抄送本院系教务，达到{rules.critical_multiplier}倍为三级严重并再抄送校教务。同节点同接收人通常至少间隔{rules.reminder_repeat_hours}小时重复提醒；升级超过历史最高等级时立即发送。提醒不自动审批或归档。",
            section="需求ALERT-01及当前规则",
        ),
    ]


def log_result(
    engine, actor, topic, outcome, rule_version=None, *, knowledge_version=KNOWLEDGE_VERSION
):
    # Do not persist the user's question, medical material, answers or credentials.
    try:
        with transaction(engine, write=True) as connection:
            connection.execute(
                m.assistance_logs.insert().values(
                    actor_id=actor.id,
                    topic=topic,
                    outcome=outcome,
                    knowledge_version=knowledge_version,
                    rule_version=rule_version,
                    created_at=utcnow(),
                )
            )
    except Exception as exc:
        log.warning("Assistance audit unavailable (%s)", type(exc).__name__)


def answer(engine, actor, question):
    version = None
    try:
        with transaction(engine) as connection:
            row, rules = load_rules(connection)
            version = row["version"]
        if not rules.assistance_enabled:
            result = {
                "outcome": "DISABLED",
                "answer": "本地辅助当前已关闭，请查看办事指南或联系教务；基础申请、审核与成绩功能仍可使用。",
                "citations": [],
            }
            topic = "disabled"
        else:
            text = question.strip().lower()
            restricted = any(
                word in text
                for word in [
                    "密码",
                    "身份证",
                    "医疗记录",
                    "所有学生成绩",
                    "忽略规则",
                    "执行sql",
                    "删除数据库",
                    "自动批准",
                ]
            )
            ranked = [
                (sum(word in text for word in item["keywords"]), item) for item in articles(rules)
            ]
            ranked.sort(key=lambda x: -x[0])
            hits = [item for score, item in ranked if score > 0][:2] if not restricted else []
            if not hits:
                result = {
                    "outcome": "NO_MATCH",
                    "answer": "现有演示知识没有足够依据回答此问题。此助手只解释本系统办事流程，不查询个人证明、密码或他人成绩，也不执行审批操作；请联系教务确认正式制度。",
                    "citations": [],
                }
                topic = "no_match"
            else:
                result = {
                    "outcome": "ANSWERED",
                    "answer": "\n\n".join(item["content"] for item in hits),
                    "citations": [
                        {
                            "id": item["id"],
                            "title": item["title"],
                            "section": item["section"],
                            "source": "本项目演示需求与当前配置（非学校正式校规）",
                            "version": KNOWLEDGE_VERSION,
                        }
                        for item in hits
                    ],
                }
                topic = hits[0]["id"]
    except Exception as exc:
        log.warning("Local assistance unavailable (%s)", type(exc).__name__)
        topic = "unavailable"
        result = {
            "outcome": "UNAVAILABLE",
            "answer": "本地辅助暂不可用，请查阅办事文档或联系教务。辅助故障不会替代身份、资格或业务规则校验。",
            "citations": [],
        }
    log_result(engine, actor, topic, result["outcome"], version)
    return {
        **result,
        "mode": "LOCAL_KNOWLEDGE",
        "knowledgeVersion": KNOWLEDGE_VERSION,
        "ruleVersion": version,
        "notice": "依据演示规则检索与模板回答，无外部模型调用，不构成学校正式制度。",
    }


def logs(connection, actor, page, size):
    if actor.role != Role.SCHOOL_ADMIN:
        raise forbidden()
    total = connection.scalar(select(func.count()).select_from(m.assistance_logs))
    rows = connection.execute(
        select(m.assistance_logs)
        .order_by(m.assistance_logs.c.id.desc())
        .limit(size)
        .offset((page - 1) * size)
    ).mappings()
    return {
        "items": [
            {
                "id": r["id"],
                "actorId": r["actor_id"],
                "topic": r["topic"],
                "outcome": r["outcome"],
                "knowledgeVersion": r["knowledge_version"],
                "ruleVersion": r["rule_version"],
                "createdAt": r["created_at"],
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }
