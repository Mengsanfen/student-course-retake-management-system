"""School-only, versioned master maintenance with immutable identities."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field, SecretStr, StrictBool, field_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import delete, func, or_, select, update

from app import models as m
from app.database import transaction
from app.errors import BusinessError, conflict, forbidden, invalid, missing
from app.retake_api import ActorDependency, csrf_documentation
from app.schemas import DTO, Role
from app.security import hash_password, utcnow
from app.validation_audit import audited, reject_if

Resource = Literal["departments", "users", "courses", "terms"]
TABLES = {
    "departments": m.departments,
    "users": m.users,
    "courses": m.courses,
    "terms": m.academic_terms,
}


class BaseWrite(DTO):
    model_config = {**DTO.model_config, "extra": "forbid", "str_strip_whitespace": True}
    expected_version: Annotated[int | None, Field(ge=1)] = None
    reason: Annotated[str, Field(min_length=2, max_length=500)]
    is_enabled: StrictBool


class DepartmentWrite(BaseWrite):
    name: Annotated[str, Field(min_length=2, max_length=100)]


class CourseWrite(DepartmentWrite):
    code: Annotated[str, Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")]
    credits: Annotated[Decimal, Field(gt=0, le=30, max_digits=3, decimal_places=1)]


class TermWrite(BaseWrite):
    name: Annotated[str, Field(min_length=2, max_length=30)]
    week_count: Annotated[int, Field(ge=1, le=30)]


class UserWrite(BaseWrite):
    username: Annotated[str, Field(min_length=2, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")]
    display_name: Annotated[str, Field(min_length=2, max_length=50)]
    role: Role
    department_id: Annotated[int, Field(ge=1)]
    password: SecretStr | None = None

    @field_validator("password")
    @classmethod
    def password_length(cls, value):
        if value is not None and not 8 <= len(value.get_secret_value().encode()) <= 72:
            raise ValueError("Password must be 8–72 UTF-8 bytes")
        return value


class PasswordWrite(DTO):
    model_config = {**DTO.model_config, "extra": "forbid"}
    expected_version: Annotated[int, Field(ge=1)]
    reason: Annotated[str, Field(min_length=2, max_length=500)]
    password: SecretStr

    _password_length = field_validator("password")(UserWrite.password_length.__func__)


WRITES = {
    "departments": DepartmentWrite,
    "users": UserWrite,
    "courses": CourseWrite,
    "terms": TermWrite,
}
Write = DepartmentWrite | CourseWrite | TermWrite | UserWrite


def school(actor):
    if reject_if("school: actor.role != Role.SCHOOL_ADMIN", (actor.role != Role.SCHOOL_ADMIN)):
        raise forbidden()


def public(row):
    return {
        to_camel(key): str(value) if isinstance(value, Decimal) else value
        for key, value in dict(row).items()
        if key != "password_hash"
    }


def locked(connection):
    # The existing singleton serializes ID allocation, last-admin checks and edits.
    if reject_if(
        "locked: connection.scalar( select(m.rule_settings.c.id).where(m.rule_settings.c.id == 1).with_for_update() ) is None",
        (
            connection.scalar(
                select(m.rule_settings.c.id).where(m.rule_settings.c.id == 1).with_for_update()
            )
            is None
        ),
    ):
        raise BusinessError(503, "RULES_UNAVAILABLE", "管理锁尚未初始化")


def exists(connection, table, *conditions):
    return connection.scalar(select(table.c.id).where(*conditions).limit(1)) is not None


def check_disable_user(connection, actor, row):
    uid = row["id"]
    if reject_if("check_disable_user: uid == actor.id", (uid == actor.id)):
        raise invalid("不能停用当前登录账号")
    if row["role"] in (Role.SCHOOL_ADMIN, Role.DEPARTMENT_ADMIN):
        others = [
            m.users.c.role == row["role"],
            m.users.c.is_enabled.is_(True),
            m.users.c.id != uid,
        ]
        if row["role"] == Role.DEPARTMENT_ADMIN:
            others.append(m.users.c.department_id == row["department_id"])
        if reject_if(
            "check_disable_user: not exists(connection, m.users, *others)",
            (not exists(connection, m.users, *others)),
        ):
            raise invalid("必须保留至少一名启用的同职责教务账号")
    if row["role"] == Role.STUDENT:
        if reject_if(
            'check_disable_user: exists( connection, m.retakes, m.retakes.c.student_id == uid, m.retakes.c.status.not_in(["REJECTED", "ARCHIVED"]), )',
            (
                exists(
                    connection,
                    m.retakes,
                    m.retakes.c.student_id == uid,
                    m.retakes.c.status.not_in(["REJECTED", "ARCHIVED"]),
                )
            ),
        ):
            raise invalid("学生仍有未办结重修申请，暂不能停用")
        pending = connection.scalar(
            select(m.applications.c.id)
            .join(m.enrollments)
            .where(
                m.enrollments.c.student_id == uid,
                m.applications.c.status.not_in(["REJECTED", "SCHEDULED"]),
            )
            .limit(1)
        )
        if reject_if("check_disable_user: pending", (pending)):
            raise invalid("学生仍有未办结缓考申请，暂不能停用")
    if row["role"] == Role.TEACHER:
        if reject_if(
            "check_disable_user: exists(connection, m.retake_classes, m.retake_classes.c.teacher_id == uid)",
            (exists(connection, m.retake_classes, m.retake_classes.c.teacher_id == uid)),
        ):
            raise invalid("教师已有重修班职责，暂不能停用；本阶段不提供职责移交")
        if reject_if(
            "check_disable_user: exists(connection, m.offerings, m.offerings.c.teacher_id == uid)",
            (exists(connection, m.offerings, m.offerings.c.teacher_id == uid)),
        ):
            raise invalid("教师已有原课程职责，暂不能停用；本阶段不提供职责移交")


def validate_change(connection, resource, values, old, actor):
    table = TABLES[resource]
    if resource == "users":
        if reject_if(
            'validate_change: old and any(values[k] != old[k] for k in ("username", "role", "department_id"))',
            (old and any(values[k] != old[k] for k in ("username", "role", "department_id"))),
        ):
            raise invalid("账号、角色与院系为身份字段，创建后不可修改")
        if reject_if(
            'validate_change: not old and not exists( connection, m.departments, m.departments.c.id == values["department_id"], m.departments.c.is_enabled.is_(True), )',
            (
                not old
                and not exists(
                    connection,
                    m.departments,
                    m.departments.c.id == values["department_id"],
                    m.departments.c.is_enabled.is_(True),
                )
            ),
        ):
            raise invalid("请选择启用的院系")
        if old and old["is_enabled"] and not values["is_enabled"]:
            check_disable_user(connection, actor, old)
        if reject_if(
            'validate_change: values["is_enabled"] and not exists( connection, m.departments, m.departments.c.id == values["department_id"], m.departments.c.is_enabled.is_(True), )',
            (
                values["is_enabled"]
                and not exists(
                    connection,
                    m.departments,
                    m.departments.c.id == values["department_id"],
                    m.departments.c.is_enabled.is_(True),
                )
            ),
        ):
            raise invalid("启用账号前须先启用其院系")
    if resource == "departments" and old and not values["is_enabled"]:
        if reject_if(
            'validate_change: exists( connection, m.users, m.users.c.department_id == old["id"], m.users.c.is_enabled.is_(True), )',
            (
                exists(
                    connection,
                    m.users,
                    m.users.c.department_id == old["id"],
                    m.users.c.is_enabled.is_(True),
                )
            ),
        ):
            raise invalid("院系仍有启用账号，不能停用")
    if resource == "courses" and old:
        if reject_if(
            'validate_change: values["code"] != old["code"]', (values["code"] != old["code"])
        ):
            raise invalid("课程代码创建后不可修改")
        if reject_if(
            'validate_change: values["credits"] != old["credits"] and ( exists(connection, m.offerings, m.offerings.c.course_id == old["id"]) or exists(connection, m.retake_classes, m.retake_classes.c.course_id == old["id"]) )',
            (
                values["credits"] != old["credits"]
                and (
                    exists(connection, m.offerings, m.offerings.c.course_id == old["id"])
                    or exists(
                        connection, m.retake_classes, m.retake_classes.c.course_id == old["id"]
                    )
                )
            ),
        ):
            raise invalid("已被开课引用的课程学分不可修改")
    if resource == "terms" and old and any(values[k] != old[k] for k in ("name", "week_count")):
        if reject_if(
            'validate_change: exists(connection, m.offerings, m.offerings.c.term == old["name"]) or exists(connection, m.retakes, m.retakes.c.term_id == old["id"]) or exists(connection, m.retake_classes, m.retake_classes.c.term_id == old["id"])',
            (
                exists(connection, m.offerings, m.offerings.c.term == old["name"])
                or exists(connection, m.retakes, m.retakes.c.term_id == old["id"])
                or exists(connection, m.retake_classes, m.retake_classes.c.term_id == old["id"])
            ),
        ):
            raise invalid("已被业务引用的学期名称和周数不可修改")
    unique = (
        ["username"] if resource == "users" else ["code"] if resource == "courses" else ["name"]
    )
    for key in unique:
        conditions = [table.c[key] == values[key]]
        if old:
            conditions.append(table.c.id != old["id"])
        if reject_if(
            "validate_change: exists(connection, table, *conditions)",
            (exists(connection, table, *conditions)),
        ):
            raise conflict("账号、代码或名称已存在，请核对后重试")


def audit(connection, actor, resource, record_id, action, before, after, reason):
    connection.execute(
        m.master_audits.insert().values(
            resource=resource,
            record_id=record_id,
            action=action,
            before_values=public(before) if before else None,
            after_values=public(after),
            reason=reason,
            operator_id=actor.id,
            created_at=utcnow(),
        )
    )


@audited("master_data.save")
def save(engine, actor, resource, body, record_id=None):
    school(actor)
    if reject_if("save: type(body) is not WRITES[resource]", (type(body) is not WRITES[resource])):
        raise BusinessError(400, "VALIDATION_ERROR", "字段与资料类别不匹配")
    if reject_if(
        "save: record_id is None and body.expected_version is not None",
        (record_id is None and body.expected_version is not None),
    ):
        raise invalid("新增资料不应提供旧版本")
    table = TABLES[resource]
    values = body.model_dump(exclude={"expected_version", "reason", "password"})
    with transaction(engine, write=True) as connection:
        locked(connection)
        old = (
            connection.execute(select(table).where(table.c.id == record_id).with_for_update())
            .mappings()
            .first()
            if record_id
            else None
        )
        if reject_if("save: record_id and old is None", (record_id and old is None)):
            raise missing()
        if reject_if(
            'save: old and body.expected_version != old["version"]',
            (old and body.expected_version != old["version"]),
        ):
            raise conflict("资料版本已更新，请重新加载后核对")
        if resource == "users":
            if reject_if(
                "save: not old and body.password is None", (not old and body.password is None)
            ):
                raise invalid("创建账号须设置初始密码（8–72个UTF-8字节）")
            if reject_if(
                "save: old and body.password is not None", (old and body.password is not None)
            ):
                raise invalid("请使用单独的密码重置操作")
        validate_change(connection, resource, values, old, actor)
        if reject_if(
            "save: old and all(old[k] == v for k, v in values.items())",
            (old and all(old[k] == v for k, v in values.items())),
        ):
            raise conflict("资料未发生变化")
        if old:
            connection.execute(
                update(table)
                .where(table.c.id == record_id)
                .values(**values, version=old["version"] + 1)
            )
            if resource == "users" and old["is_enabled"] and not values["is_enabled"]:
                connection.execute(delete(m.sessions).where(m.sessions.c.user_id == record_id))
        else:
            record_id = (connection.scalar(select(func.max(table.c.id))) or 0) + 1
            if resource == "users":
                values["password_hash"] = hash_password(body.password.get_secret_value())
            connection.execute(table.insert().values(id=record_id, **values, version=1))
        after = connection.execute(select(table).where(table.c.id == record_id)).mappings().one()
        audit(
            connection,
            actor,
            resource,
            record_id,
            "UPDATE" if old else "CREATE",
            old,
            after,
            body.reason,
        )
        return public(after)


@audited("master_data.reset_password")
def reset_password(engine, actor, uid, body):
    school(actor)
    if reject_if("reset_password: len(body.reason.strip()) < 2", (len(body.reason.strip()) < 2)):
        raise invalid("修改原因至少2字")
    with transaction(engine, write=True) as connection:
        locked(connection)
        old = (
            connection.execute(select(m.users).where(m.users.c.id == uid).with_for_update())
            .mappings()
            .first()
        )
        if reject_if("reset_password: old is None", (old is None)):
            raise missing()
        if reject_if(
            'reset_password: old["version"] != body.expected_version',
            (old["version"] != body.expected_version),
        ):
            raise conflict("资料版本已更新，请重新加载后核对")
        connection.execute(
            update(m.users)
            .where(m.users.c.id == uid)
            .values(
                password_hash=hash_password(body.password.get_secret_value()),
                version=old["version"] + 1,
            )
        )
        connection.execute(delete(m.sessions).where(m.sessions.c.user_id == uid))
        after = connection.execute(select(m.users).where(m.users.c.id == uid)).mappings().one()
        audit(connection, actor, "users", uid, "RESET_PASSWORD", old, after, body.reason.strip())
        return public(after)


def create_router(engine):
    router = APIRouter(prefix="/api/v1/admin", tags=["基础资料管理"])
    write = [Depends(csrf_documentation)]

    @router.get("/master-audits")
    def history(
        actor: ActorDependency,
        page: Annotated[int, Query(ge=1, le=100000)] = 1,
        size: Annotated[int, Query(ge=1, le=100)] = 20,
    ):
        school(actor)
        with transaction(engine) as connection:
            total = connection.scalar(select(func.count()).select_from(m.master_audits))
            rows = connection.execute(
                select(m.master_audits)
                .order_by(m.master_audits.c.id.desc())
                .offset((page - 1) * size)
                .limit(size)
            ).mappings()
            return {"items": [public(r) for r in rows], "page": page, "size": size, "total": total}

    @router.get("/{resource}")
    def records(
        resource: Resource,
        actor: ActorDependency,
        page: Annotated[int, Query(ge=1, le=100000)] = 1,
        size: Annotated[int, Query(ge=1, le=100)] = 20,
        keyword: Annotated[str, Query(max_length=100)] = "",
        enabled: bool | None = None,
    ):
        school(actor)
        table = TABLES[resource]
        conditions = []
        if keyword.strip():
            names = (
                [table.c.username, table.c.display_name]
                if resource == "users"
                else [table.c.name, table.c.code]
                if resource == "courses"
                else [table.c.name]
            )
            conditions.append(
                or_(*(col.contains(keyword.strip(), autoescape=True) for col in names))
            )
        if enabled is not None:
            conditions.append(table.c.is_enabled == enabled)
        with transaction(engine) as connection:
            total = connection.scalar(select(func.count()).select_from(table).where(*conditions))
            rows = connection.execute(
                select(table)
                .where(*conditions)
                .order_by(table.c.id)
                .offset((page - 1) * size)
                .limit(size)
            ).mappings()
            return {"items": [public(r) for r in rows], "total": total, "page": page, "size": size}

    @router.post("/{resource}", status_code=201, dependencies=write)
    def create(resource: Resource, body: Write, actor: ActorDependency):
        return save(engine, actor, resource, body)

    @router.put("/{resource}/{record_id}", dependencies=write)
    def edit(resource: Resource, record_id: int, body: Write, actor: ActorDependency):
        return save(engine, actor, resource, body, record_id)

    @router.post("/users/{uid}/password", dependencies=write)
    def password(uid: int, body: PasswordWrite, actor: ActorDependency):
        return reset_password(engine, actor, uid, body)

    return router
