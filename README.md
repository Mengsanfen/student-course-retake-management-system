# 高校学生课程缓考与重修管理系统

基于 B/S 架构的毕业设计。原始研究内容保留在项目根目录的 Word 文件中；需求细化、设计决策、代码和验证记录随功能一起维护。

## 当前阶段

M1–M4 已分别验收并推送，M4 提交为 `d84a7af`。用户已验收当前功能分支 `codex/m4-master-data-xlsx` 的阶段成果，范围包括基础资料管理、原生 XLSX、个性化重修选课顾问、完善性补齐及答辩工作台。流程和测试记录见 [教务工作台与操作体验验证](docs/24-campus-workspace.md)，与原始要求的核查见 [完善性核查](docs/18-completeness-audit.md)。

## 技术方案

当前版本为 0.7.0，数据库迁移为 0006，按已确认的演示规则运行。逐人名单 XLSX、三级预警与消息优先级、校验审计、缓考率及重修率的口径和测试分别见 [完善性实现](docs/21-completeness-implementation.md) 和 [测试报告](docs/22-completeness-test-report.md)。

- 后端：Python 3.12+、FastAPI、Pydantic、SQLAlchemy 2、Alembic、Uvicorn。
- 前端：Vue 3、TypeScript、Vite、Element Plus。
- 数据库：当前本地运行MySQL 8.0.36，已从SQLite同步原有数据并通过Alembic迁移；保留SQLite作为便携开发和回归测试选项。
- 会话：同源 HttpOnly Cookie + CSRF 防护；服务端校验角色、归属与审核节点。
- 依赖：uv管理Python环境并提交uv.lock；npm依赖由package-lock.json锁定。

## 本地启动

在项目根目录打开两个PowerShell终端：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Target backend
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Target frontend
```

打开 http://127.0.0.1:5173/；学生20240001、教师teacher01、院系dept01、校教务admin，演示密码均为`Demo@2026`。API交互文档 http://127.0.0.1:8080/docs ，完整流程见验收清单。

## 文档入口

| 文档 | 内容 |
| --- | --- |
| [需求规格](docs/01-requirements.md) | 需求编号、权限、规则、状态机、智能特性边界 |
| [架构与数据库](docs/02-design.md) | 分层设计、ER 图、数据字典、事务与安全 |
| [接口约定](docs/03-api.md) | 已实现接口、错误码、后续接口规划 |
| [开发与部署](docs/04-development.md) | 环境、启动、MySQL 配置、版本控制约定 |
| [迭代与验收](docs/05-roadmap-acceptance.md) | 里程碑、验收步骤、待确认事项 |
| [测试记录](docs/06-test-report.md) | 自动化与手工验证结果 |
| [论文资料索引](docs/07-thesis-evidence.md) | 需求到实现的证据与论文素材目录 |
| [AI扩展与选型](docs/08-ai-and-stack-decision.md) | FastAPI/Java比较、AI建议与模块边界 |
| [MySQL同步记录](docs/09-mysql-migration.md) | 本地数据库、数据核对、测试隔离与恢复位置 |
| [M2设计与验收](docs/10-m2-retake-design.md) | 重修规则、数据表、接口、并发策略、验收步骤 |
| [M2测试记录](docs/11-m2-test-report.md) | 双数据库回归、浏览器联调、证据及限制 |
| [M3设计与验收](docs/12-m3-arrangements-grades.md) | 缓考安排、冲突口径、成绩版本、确认归档、API与验收步骤 |
| [M3测试记录](docs/13-m3-test-report.md) | 双数据库回归、迁移保留核对、浏览器证据与边界 |
| [M4设计与验收](docs/14-m4-assistance-management.md) | 本地辅助、提醒路由与去重、统计口径、规则版本及API |
| [M4测试记录](docs/15-m4-test-report.md) | 双数据库回归、后台重试、浏览器及迁移证据 |
| [基础资料与XLSX设计](docs/16-master-data-xlsx.md) | 四类资料、身份/历史保护、审计、原生工作簿及验收 |
| [基础资料与XLSX测试](docs/17-master-data-xlsx-test-report.md) | 双库回归、升级保留、文件和浏览器证据 |
| [原始要求符合性核查](docs/18-completeness-audit.md) | 逐项覆盖、明确缺口和补齐顺序 |
| [个性化重修选课顾问](docs/19-retake-advisor.md) | 资格、冲突、偏好建议、模型适配边界及验收 |
| [完善性与顾问测试](docs/20-advisor-test-report.md) | 顾问阶段历史回归与浏览器证据 |
| [完善性补齐设计与验收](docs/21-completeness-implementation.md) | 逐人名单、分级预警、校验审计、缓考率/重修率 |
| [完善性补齐测试](docs/22-completeness-test-report.md) | 11 月 30 日双库回归、迁移保护、浏览器与 XLSX 解析证据 |
| [答辩完善与兼容性验证](docs/23-defense-polish-test-report.md) | 高重修率标记、名单搜索、窄屏、浏览器与 Excel/WPS 实测 |
| [教务工作台与操作体验验证](docs/24-campus-workspace.md) | 高校教务流程参考、角色导航、操作反馈和用户验收步骤 |
| [变更记录](CHANGELOG.md) | 每阶段交付内容及验收状态 |

启动方式、演示账号和验收流程见开发文档与迭代文档。所有演示数据均为虚构数据。请勿上传真实医疗证明到演示环境。
