# M3 缓考安排、重修成绩与归档

版本0.4.0，开发分支codex/m3-arrangements-grades。M2提交f9332cad48061ab02e5dcb82f5f900645b84f922已于2026-11-28按用户验收授权推送。本阶段已于2026-11-29获用户独立验收及提交推送授权。

## 1. 范围和演示制度

对应EXAM-01、GRADE-01。校教务为已终审通过的缓考申请发布考试安排，学生、原任课教师和本院教务按原申请范围查看。重修授课教师为本班已选课学生录入或更正成绩，校教务核对后确认归档，学生查看正式成绩。归档记录与原不及格成绩分别保存。

学校尚未提供正式管理办法，因此本章制度为可演示假设，不作为实际校规：

| 事项 | 当前规则 |
| --- | --- |
| 缓考安排人 | 仅SCHOOL_ADMIN；教师为原课程任课教师，不能另行指定监考人员 |
| 安排范围 | 仅APPROVED/SCHEDULED申请；考试开始须晚于当前时间，且不早于原考试开始后120分钟 |
| 考试时长 | 30–240分钟；原课程考试因缺少结束时间，演示统一按120分钟估算 |
| 日期与时区 | 接口必须有时区；UTC保存和返回，页面输入、显示和站内通知均为北京时间UTC+8 |
| 教室 | 去首尾空白、英文字母转大写；教室编号精确匹配，未建物理教室别名库 |
| 调整 | 考试尚未开始时可调整时间、时长和教室；说明至少2字，记录完整历史并重新通知 |
| 冲突 | 检查已安排缓考的学生、任课教师、教室占用，以及学生或教师的未出分原课程考试 |
| 成绩 | 本重修班授课教师录入0–100分，最多2位小数；零分、不及格、满分均为有效成绩 |
| 送交与更正 | 保存即进入GRADED；归档前教师可更正，每次必须说明，保留前后值、操作人、时间和版本 |
| 公布 | 学生在ARCHIVED后查看正式成绩和历史；归档前仅看到办理状态，不返回待确认分数 |
| 确认归档 | 校教务明确确认当前版本，填写至少2字意见；不及格的重修成绩同样可归档 |
| 归档锁定 | 归档后业务API禁止修改成绩、重复归档和删除；原成绩不覆盖，归档快照独立保存 |

本阶段不含缓考考试后的成绩录入/归档、归档后更正审批、批量成绩导入、学籍系统对接、绩点/学分认定或纸质成绩单生成。缓考流程本阶段到SCHEDULED；重修流程到ARCHIVED。需要更正已归档成绩时应先制定审批制度，再实现新的更正流程，不能直接解锁覆盖。

## 2. 状态和权限

```mermaid
stateDiagram-v2
    state "缓考安排" as E {
      APPROVED --> SCHEDULED: 校教务发布
      SCHEDULED --> SCHEDULED: 考前调整并增加版本
    }
    state "重修成绩" as G {
      ENROLLED --> GRADED: 本班教师录入
      GRADED --> GRADED: 本班教师说明更正
      GRADED --> ARCHIVED: 校教务确认当前版本
    }
```

| 角色 | 缓考查询 | 发布/调整 | 成绩查询 | 录入/更正 | 确认归档 |
| --- | --- | --- | --- | --- | --- |
| 学生 | 本人申请 | 否 | 本人；归档前隐藏分数与修改历史 | 否 | 否 |
| 授课教师 | 本人原开课申请 | 否 | 本人重修班学生 | 仅本人重修班 | 否 |
| 院系教务 | 本院学生 | 否 | 本院学生 | 否 | 否 |
| 校教务 | 全校 | 是 | 全校 | 否 | 是 |

所有写操作仍需服务端会话和CSRF。请求不接收学生、教师、操作人ID或目标状态。M1/M2申请详情增加结果摘要，通知仍关联原申请；进入“考试与成绩”可查看完整安排、修订和档案。

## 3. 数据与迁移

新增Alembic迁移0003，不改写0001/0002；扩展缓考状态CHECK和重修状态CHECK。

| 表 | 关键字段与约束 |
| --- | --- |
| deferral_exam_arrangements | application_id唯一；starts_at/ends_at、room、version≥1、updated_by/at；结束晚于开始；时间区间索引 |
| deferral_exam_revisions | arrangement_id、version唯一；每版完整时间、教室、原因、操作人和时间 |
| retake_grades | 重修enrollment_id唯一；score(5,2)在0–100、version≥1、更新人和时间 |
| retake_grade_revisions | grade_id+version唯一；old_score可空、score、原因、操作人和时间；首次旧值为空 |
| retake_grade_archives | grade_id唯一；grade_version、重修分数、原分数、学生/课程/学期/班级/教师文本快照、归档人/时间/意见 |

```mermaid
erDiagram
    deferral_applications ||--o| deferral_exam_arrangements : arranged
    deferral_exam_arrangements ||--|{ deferral_exam_revisions : versions
    retake_applications ||--o| retake_enrollments : enrolled
    retake_enrollments ||--o| retake_grades : assessed
    retake_grades ||--|{ retake_grade_revisions : revisions
    retake_grades ||--o| retake_grade_archives : confirmed
```

原enrollments.score不覆盖。归档后的正式重修成绩在“考试与成绩→成绩档案”查看，“我的课程”继续显示原选课成绩。文本快照可防止后续修改学生或课程名称影响既有档案的学业信息；归档操作人的显示姓名仍由账号表查询。

MySQL业务库升级前保存忽略文件.runtime/backups/m2-before-m3.sql及旧表指纹m2-business-fingerprints.json；升级后0003，原17张业务表全部旧列值与行数一致：1份缓考、3条审核、7条通知、3个重修班、0份重修申请，其他基础表与会话也一致。备份含私人配置/数据，不能提交仓库。恢复须在维护窗口验证，未进行恢复演练，不能把备份存在视为恢复已验证。

SQLite批量重建被引用表时，迁移连接在事务外暂关外键、使用BEGIN IMMEDIATE执行迁移，提交前foreign_key_check，最后恢复外键。正常请求仍强制外键；测试覆盖带M2关联数据的升级与外键恢复。依据[官方Alembic批量迁移说明](https://alembic.sqlalchemy.org/en/latest/batch.html#dealing-with-referencing-foreign-keys)。MySQL使用原生ALTER；DDL隐式提交，升级失败须检查实际版本和表结构，不能假设全部DDL自动回滚。

有M3学业证据时，0003降级主动拒绝丢弃数据；不要直接downgrade或手工修改状态。无M3记录时可在隔离库验证降级和升级。正式恢复优先使用核验过的完整备份。

## 4. 冲突、并发与一致性

考试区间用半开区间[start,end)：start < other_end且other_start < end才冲突，前一场结束时刻可接下一场。缓考对同一学生、同一任课教师或相同标准化教室任一冲突即拒绝。原课程考试查询学生或任课教师参与且未出分的课程；原考试缺少教室字段，因此仅检查学生/教师。未提供学期起始日期及每节课钟点，M2周次节次课表不能可靠换算为具体日期，本阶段不声称检查考试与上课冲突。

MySQL所有缓考发布/调整先按ID顺序锁定校教务账号行，再锁申请，统一串行完成占用检查与写入，避免空表时两位教务同时安排冲突考试。该演示方案偏保守，未做高并发排考性能承诺。SQLite写事务开始即BEGIN IMMEDIATE。

成绩录入/更正/归档按重修班→重修申请→成绩顺序锁定，与选课的班级锁保持一致。expectedVersion首次为0，之后必须等于最新版本；归档必须携带核对过的成绩版本。修改与归档竞争时只有一个操作成功，另一方409并要求重新读取；不会把未核对的新成绩归档。

安排/成绩当前值、修订、状态与通知在同一事务。任何通知写入失败，整次业务操作回滚。重复操作或无变化写入409，不产生额外版本或重复档案。归档锁定由业务API和唯一约束保证，数据库管理员仍有管理权限；不能宣称具备防篡改签名或数据库级不可变存储。

## 5. API约定

以下路径前缀/api/v1；读取需登录，写入另需X-CSRF-TOKEN。

| 方法与路径 | 输入/过滤 | 结果与权限 |
| --- | --- | --- |
| GET /deferral-arrangements | page、size≤100、status=APPROVED/SCHEDULED可选 | 分页ExamDetail；按原缓考范围 |
| GET /deferral-arrangements/{applicationId} | 申请编号 | application、teacherName、originalExamAt、arrangement、revisions；非通过状态409 |
| POST /deferral-arrangements/{applicationId} | startsAt带时区、durationMinutes、room、expectedVersion、reason | 发布/调整，200；仅校教务 |
| GET /retake-results | page、size≤100、status=ENROLLED/GRADED/ARCHIVED可选、classId可选 | 分页ResultDetail；按原重修范围过滤 |
| GET /retake-results/{applicationId} | 重修申请编号 | application、teacherName、score、version、updatedAt、operatorName、revisions、archive；未选课409 |
| POST /retake-results/{applicationId}/grades | score、expectedVersion、reason | 200；本重修班教师 |
| POST /retake-results/{applicationId}/archive | expectedVersion≥1、comment、confirm必须是布尔true | 200；校教务，返回归档快照 |

Arrangement包含id、startsAt、endsAt、room、version、operatorName、updatedAt；历史逐版保留完整安排。GradeRevision包含version、oldScore、score、reason、operatorName、createdAt。GradeArchive包含档案ID、成绩版本、原成绩和重修成绩、学业文本快照、归档人、意见和时间。学生未归档时score/updatedAt/operatorName为null、version=0、revisions=[]、archive=null，避免待确认分数泄漏。0分不得按空值处理。

```json
{"startsAt":"2027-01-20T09:00:00+08:00","durationMinutes":120,"room":"C301","expectedVersion":0,"reason":"期末缓考统一安排"}
```

```json
{"score":82.25,"expectedVersion":1,"reason":"复核答卷后更正总分"}
```

```json
{"expectedVersion":2,"comment":"已核对学生、班级与最新分数","confirm":true}
```

400表示字段/时区/精度错误；403表示角色、范围或CSRF不符；404记录不存在；409表示状态、冲突、过期版本、重复或已锁定；422表示业务时间/空白说明等不符。失败后应重新读取并由人员核对，不自动重放写请求。

## 6. 用户验收步骤

演示地址5173，密码Demo@2026；使用虚构数据。已有M1通过的缓考申请可直接使用；没有时先按05文档创建并通过三级审核。浏览器自动化验收使用隔离测试库和5174，业务库不注入测试成绩。

1. admin登录→考试与成绩→缓考安排。打开已通过的申请，应显示学生、课程、原考试、任课教师和“待安排”。
2. 选择晚于原考试结束的未来日期（原考试按120分钟），设置120分钟、C301和说明，发布。应显示“已安排v1”，历史含本次安排。
3. 修改教室为C302并填写原因，发布调整。应显示v2，历史保留v1；考试开始后不能修改。若同一学生/教师或教室已有重叠考试，发布被拒绝，页面保留输入便于调整。
4. 学生20240001与teacher01分别登录，从消息中心打开通知，原申请详情应显示最新时间、地点和版本；“考试与成绩”中可查完整历史。20240002、teacher02、dept02不能读取该学生的数据结构安排。
5. 按10文档使学生的程序设计基础52分课程完成重修申请、双级审核并选周六班（teacher01）。也可继续使用尚未录分的已选课记录。
6. teacher01登录→考试与成绩→重修成绩录入→录入/更正，输入75分及说明，保存。状态“待确认归档”，历史v1。更正为82.25并说明，历史含75→82.25、v2。可另测0与100、空白说明；超过范围/精度由控件或后端阻止。额外录入会增加版本，完成边界测试后可更正回82.25，并以页面实际最新版本为准。
7. 学生登录，在重修成绩和原申请摘要中只能看到待确认状态，正式分数尚未公布。dept01可以核对本院待归档分数，不能录分或归档。
8. admin登录→重修成绩，核对学生、班级、当前分数及最新版本和修改历史（只做基础步骤时为82.25分/v2，额外测试后版本会更高），填写意见并勾选确认，再点“确认归档”。状态“已归档”，显示归档编号、原52分、确认时的重修分数和版本、人员和时间。
9. 学生从通知或成绩档案查看82.25分及档案；“我的课程”原52分仍保留。teacher01只能查已归档记录，无修改表单；校教务不能重复归档。
10. 查看13文档的旧版本、并发归档与事务回滚证据；这些精确负面场景已由API测试覆盖，不要求在已归档记录上再次手工录分。若希望手工检查旧版本拒绝，必须在第8步归档前，用两个教师页面打开同一版本，一方更正后另一方保存应409，再重新加载核对。归档一旦成功，该记录即不能再用于更正验收。

默认种子只有20240001的一门52分课程和一个演示学期，同学生/课程/学期有效申请不能重复；归档后该申请仍有效。请在首次归档前完成全部编辑检查。若这份记录已经归档，当前页面只能复核只读结果，不能重新发起同样的完整录分流程；完整重验需要另行准备隔离测试数据，不能手工解锁、删除档案或改写业务库。

用户已于2026-11-29明确“M3验收通过”，授权先提交推送M3再开发M4。M3完成不代表M4智能辅助、统计或M5交付已完成。
