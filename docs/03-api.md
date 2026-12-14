# API接口说明

基础路径`/api/v1`，UTF-8 JSON。除health、CSRF获取、登录外需要会话。登录使用form-urlencoded；上传使用multipart；其他写请求使用JSON。登录与所有写操作都带CSRF头。错误格式`{"code":"RULE_VIOLATION","message":"该课程已出分，不能申请缓考"}`。

后端框架为FastAPI，当前应用版本0.3.0（框架依赖版本见uv.lock）；自动契约见`/openapi.json`，交互文档见`/docs`、`/redoc`。业务接口需要同源会话，登录前后GET csrf取得最新令牌，写接口含X-CSRF-TOKEN。M2接口和样例详见10文档；本篇保留M1接口基线。

## 1. 已实现接口（M1）

| 方法 | 路径 | 权限/请求 | 成功响应 |
| --- | --- | --- | --- |
| GET | /health | 公开 | 200，status/version/backend（FastAPI），检查数据库连通 |
| GET | /auth/csrf | 公开，建立/使用会话 | 200，token/headerName |
| POST | /auth/login | username、password表单，CSRF | 200，轮换会话；失败401 |
| GET | /auth/me | 登录用户 | 200，id/username/displayName/role/departmentId/departmentName |
| POST | /auth/logout | 登录会话及CSRF | 200，会话失效 |
| GET | /courses | 学生本人 | 200，Course数组 |
| POST | /attachments | 学生，file字段 | 201，id/originalName/sizeBytes及Location |
| GET | /attachments/{id} | 上传者或对应申请授权人员 | 200，下载流；no-store；未绑定材料仅上传者可读 |
| POST | /deferrals | 学生，enrollmentId/attachmentId/reason | 201，Detail及Location |
| GET | /deferrals | 自动按角色限定范围 | 200，Page<Application> |
| GET | /deferrals/{id} | 本人/任课教师/本院教务/校教务 | 200，Detail |
| POST | /deferrals/{id}/reviews | 当前节点审核人，decision/comment | 200，更新后的Detail |
| GET | /notifications | 登录者本人 | 200，Page<Notice> |
| POST | /notifications/{id}/read | 通知接收人，CSRF | 204 |

分页参数：`page=1&size=20`；page取1–100000，size取1–100。申请列表可加`pendingOnly=true`；审核人据当前角色取对应待办。排序：申请按createdAt及id倒序，通知按id倒序。分页结果为`{items:[],page:1,size:20,total:0}`。列表不返回密码、存储文件名或其他用户材料地址。

Course：`id`是选课记录ID，用于申请的enrollmentId；另含courseName、courseCode、term、credits、teacherName、examAt、score（null表示未出分）。

Application：id、enrollmentId、attachmentId、attachmentName、courseName、courseCode、studentName、studentNumber、departmentName、term、reason、status、createdAt、updatedAt。

Detail：`{application:Application,approvals:Approval[]}`。Approval含id、stage、reviewerName、decision、comment、createdAt。时间为ISO8601 UTC字符串，客户端按北京时间展示。

Notice：id、title、content、applicationId、retakeApplicationId、isRead、createdAt。applicationId指缓考，retakeApplicationId指重修；前端据对应字段打开详情。客户端显示最近100条，申请列表分页。

## 2. 请求例子

```json
{"enrollmentId":1,"attachmentId":1,"reason":"因身体不适需就医，申请课程缓考并提交相关证明材料。"}
```

```json
{"decision":"REJECT","comment":"证明材料不清晰，请补充后重新提交。"}
```

decision只接受APPROVE或REJECT。REJECT的comment不可为空；comment最多500字。提交理由10–1000字，trim后至少10字。服务端根据身份和当前状态决定下一节点，忽略客户端额外的申请人或目标状态字段。

会话调用顺序：GET csrf → 用返回headerName/token执行登录 → 再GET csrf获取轮换后的令牌 → 调用受保护接口。浏览器自动带同源Cookie；客户端不保存密码或会话令牌到localStorage。CSRF失效时提示刷新，不自动重试业务写操作。

## 3. 状态码和业务错误

| HTTP | code | 含义 |
| --- | --- | --- |
| 400 | VALIDATION_ERROR / INVALID_REQUEST | 格式、字段长度、枚举、必填或分页参数错误 |
| 401 | UNAUTHENTICATED / BAD_CREDENTIALS | 未登录、会话失效或账号密码错误 |
| 403 | FORBIDDEN | 角色、数据归属或CSRF校验不通过 |
| 404 | NOT_FOUND | 记录不存在，或通知不属于本人 |
| 409 | STATE_CONFLICT / DATA_CONFLICT | 重复申请、材料复用、错序或并发审核 |
| 413 | FILE_TOO_LARGE | 上传超过配置上限 |
| 422 | RULE_VIOLATION | 资格、截止时间、驳回理由、文件格式等不满足业务条件 |
| 500 | INTERNAL_ERROR | 通用服务错误，服务端日志保留异常信息 |
| 503 | SERVICE_UNAVAILABLE | 数据库操作暂不可用，需重试或联系管理员 |

## 4. M2接口及后续规划

M2已实现：retake-meta、retakes、retakes/{id}、retakes/{id}/reviews、retake-classes、retake-classes/{id}（PATCH）、retake-classes/{id}/conflict-check、retake-enrollments、retake-classes/{id}/students、timetable。权限、输入输出和验收见10文档；OpenAPI同步生成。

M3已实现：deferral-arrangements、deferral-arrangements/{applicationId}（GET/POST）、retake-results、retake-results/{applicationId}、retake-results/{applicationId}/grades和retake-results/{applicationId}/archive。完整参数、权限、版本校验、学生成绩隐藏规则见[12文档](12-m3-arrangements-grades.md)。OpenAPI当前版本0.6.0。

M4已实现接口以第5节为准；基础资料与原生XLSX补齐见第6节。

## 5. M4已实现接口

/rules（GET/PUT）、/rules/history、/reminders、/reminder-events、/reminder-runs（GET/POST）、/assistance/questions（POST）、/assistance/logs、/statistics/meta、/statistics、/statistics/export。当前规则可读，写入及审计/手动巡检仅校级；统计只限院系/校级，院系后端强制范围。字段、计时、输出和错误语义见14文档，OpenAPI同步生成。

## 6. 基础资料与原生XLSX接口

校级专用GET/POST /admin/{resource}、PUT /admin/{resource}/{id}，resource为users/departments/courses/terms；POST /admin/users/{id}/password；GET /admin/master-audits。写请求需CSRF、修改原因和旧版本，字段/历史保护见16文档。GET /statistics/export.xlsx与既有统计使用相同权限和筛选，返回正确MIME的原生工作簿。

## 7. 个性化重修选课顾问

POST /assistance/retake-advice（学生、有效会话、CSRF）：enrollmentId、termId、preferredWeekdays、avoidPeriods、question及useModel。只接受本人选课记录，返回申请资格、已有申请状态、候选班级可行性、冲突依据、偏好排序、下一步与规则/算法版本；不创建业务记录或占座。严格字段和错误语义见19文档。

## 完善性补齐 API（0.7.0/0006）

| 方法/路径（均在/api/v1） | 参数与权限 |
| --- | --- |
| GET /statistics/roster | 校级/本院系教务。departmentId/courseId/term/source(DEFERRAL或RETAKE)/status/classId/className/studentNumber/createdFrom/createdTo；page/size分页，含total/scope/generatedAt/basis |
| GET /statistics/roster.xlsx | 同筛选同权限，导出全部匹配记录，上限10000行，超限422 |
| GET /statistics/rates | 校级/本院系教务。departmentId/courseId/originalTerm/dimension(department/course/term)，无申请日期筛选 |
| GET /statistics/rates.xlsx | 相同率数据与筛选，百分比以0–1数值＋百分比格式输出，含课程重修率标记表 |
| GET /validation-audits | 校级全部/院系本院操作账号范围，page/size/outcome(PASSED/REJECTED/FAILED)，其他角色403 |

率数据total和groups含populationUnits/uniqueStudents/deferralUnits/retakeUnits/deferralRate/retakeRate；率是0–100百分数或null。学期按原修读学期，分子只计批准后状态，完整定义见21。

答辩完善增加 `retakeFlagRule` 和 `courseFlags`，按当前筛选汇总课程，标记为 `HIGH`、`LOW_SAMPLE` 或 `NORMAL`，详见23。名单的 `studentNumber` 匹配完整学号，`className` 匹配班级名称中的字面关键词，二者都应用于名单 XLSX。另可在 `GET /retake-classes` 使用 `className`，该筛选与授课教师范围、课程和重修学期条件共同生效。

规则新增warningMultiplier默认2、criticalMultiplier默认3；三级必须大于二级；PUT /rules继续要求全部字段和expectedVersion。GET /rules/history的历史JSON不回写，旧版本缺省值按2/3解释。reminders/reminder-events新增warningLevel/isEscalated；notifications新增category/priority/warningLevel，按priority DESC、id DESC排序。

validation-audits为证据表原字段输出（snake_case）：request_id/actor_id/actor_role/department_id/action/outcome/http_status/rule_version/checks/created_at；checks是有序code/passed/facts列表，未执行校验不伪造。写操作返回X-Request-ID。AUDIT_UNAVAILABLE返回503，AUDIT_CAPACITY返回422；核心业务写与成功审计原子提交。资格不符/冲突仍使用原422/409，详见21。

## 8. 教务工作台接口

| 方法与路径（均在 `/api/v1`） | 参数或返回值 |
| --- | --- |
| `GET /auth/options` | 登录前可用。仅返回 `demoMode`，前端据此决定是否显示演示账号。 |
| `GET /workspace/overview` | 需要有效会话。返回 `deferralTotal`、`deferralPending`、`retakeTotal`、`retakePending`、`unread`。业务计数沿用原有数据范围，待办按审核节点计算，学生的待处理数含本人流程中的审核节点，未读数覆盖全部页。 |
| `GET /deferrals`、`GET /retakes` | 保留 `page`、`size`、`pendingOnly`。新增可选 `q` 和 `status`，组合时同时生效。课程名称、课程编码、学生姓名和学号按字面关键词匹配，数字或 `#` 加数字可匹配申请编号。`status` 使用相应业务的状态枚举。 |
| `GET /notifications` | 保留 `page`、`size`。新增可选 `category`（`NORMAL`、`TODO`、`ALERT`）和 `unreadOnly`。返回值仅含当前接收人的匹配消息，保留优先级与倒序排列。 |
