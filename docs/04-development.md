# 开发、运行与部署手册

## 1. 环境

Python 3.12+、uv、Node 22.12+或24、npm。无需Java或Maven。uv管理项目内`backend/.venv`；首次启动可设置PROJECT_PYTHON为Python解释器绝对路径。脚本依次使用该变量、现有虚拟环境、Codex附带Python或uv的Python 3.12选择机制，不更改系统环境。

后端依赖由`backend/pyproject.toml`定义、`backend/uv.lock`锁定；执行uv sync --locked保证一致。前端锁文件为package-lock.json，首次安装需要PyPI/npm网络。uv安装见https://docs.astral.sh/uv/getting-started/installation/ 。依赖缓存放在项目`.runtime`且Git忽略；不提交虚拟环境、缓存、数据库、会话或材料。

## 2. 本地启动（PowerShell）

项目根目录打开两个终端：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Target backend
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1 -Target frontend
```

前端http://127.0.0.1:5173，后端http://127.0.0.1:8080。启动脚本仅在缺少node_modules时执行npm ci；依赖更新后手动npm ci。前端`/api`由Vite代理到8080，确保Cookie同源与CSRF正常工作。端口占用时先检查对应进程，不能随意终止未知服务。

后端开发脚本执行锁定依赖安装、Alembic upgrade和演示种子初始化，再启动Uvicorn。该脚本仅供本地演示，会设置DEMO_MODE=true。空库首次生成虚构数据；演示密码统一`Demo@2026`，可在首次建库前设置DEMO_PASSWORD（8–72个UTF-8字节）。变量变化不重置已有密码。

交互文档：http://127.0.0.1:8080/docs；OpenAPI：http://127.0.0.1:8080/openapi.json。生产可限制文档访问。认证请求依赖Cookie和X-CSRF-TOKEN，登录前后分别GET /api/v1/auth/csrf，不能只在Swagger中填写用户名而忽略CSRF。

| 角色 | 账号 |
| --- | --- |
| 学生（主验收） | 20240001 |
| 另一学生（隔离验证） | 20240002 |
| 另一院系学生 | 20240003 |
| 任课教师（数据结构、数据库） | teacher01 |
| 另一任课教师（计算机网络） | teacher02 |
| 本院教务 | dept01 |
| 另一院系教务 | dept02 |
| 校教务 | admin |

当前连接本机MySQL 8.0.36的`retake_management`数据库，由忽略的`backend/.env`配置。使用仅限127.0.0.1及项目数据库权限的retake_app账号，root密码不保存在项目中。原SQLite库`backend/.data/retake.sqlite3`、迁移前备份和旧H2文件均保留。材料仍在`backend/.uploads`，路径未变。会话固定有效期默认30分钟，可用SESSION_MINUTES配置；演示考试时间保留首次初始化值。不要删除数据库“解决”迁移错误。

## 3. 检查与构建

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check.ps1
```

后端执行pytest/httpx集成测试；前端执行vue-tsc和Vite构建。默认测试使用`.runtime/pytest-fastapi-tmp`下SQLite文件与临时材料，不修改业务库。每次运行会重建专用临时目录，不能存放人工资料。加`-Database mysql`只跑MySQL，加`-Database both`分别跑两套；MySQL凭据从忽略的`backend/.env.mysql-test`读取，测试仅接受本机`retake_management_test`库，每个用例前后删除该测试库的业务行，禁止填业务库地址。

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check.ps1 -Database both
```

JUnit分别在`.runtime/pytest-fastapi.xml`及`.runtime/pytest-mysql.xml`，摘要见测试记录。测试不能代替用户验收。

独立后端命令（backend内）：`uv run --locked pytest -q`或追加`--database mysql`。默认使用`backend/.runtime`下的临时目录，统一脚本则使用根目录`.runtime`。

## 4. MySQL及部署方案

当前实测MySQL 8.0.36，业务库retake_management采用utf8mb4、utf8mb4_0900_as_cs排序规则及InnoDB。环境变量DATABASE_URL示例：`mysql+pymysql://retake_app:URL_ENCODED_PASSWORD@127.0.0.1:3306/retake_management?charset=utf8mb4`，密码特殊字符须URL编码。`.env.example`提供模板；`.env`和`.env.mysql-test`均忽略，不能提交。生产设置DEMO_MODE=false、UPLOAD_DIR持久目录、COOKIE_SECURE=true，勿运行演示种子。以下命令在backend执行：

```powershell
uv sync --locked --no-dev
uv run --locked --no-dev python -m app.manage upgrade
uv run --locked --no-dev uvicorn app.main:app --host 127.0.0.1 --port 8080
```

反向代理提供HTTPS及前端dist，将/api转发后端，不直接暴露公网。数据库和材料一起备份，暂停写入或使用一致性快照；SQLite必须使用备份API或停服完整备份，不能忽略WAL。本次已使用SQLite备份API并保留原库，导入MySQL后逐列核对。MySQL迁移及并发回归已实测，Docker不是本地MySQL的前提；生产环境完整恢复演练仍待后续进行。

本次迁移过程及恢复位置见09文档。`python -m app.bootstrap_mysql`只供新空环境一次性创建本地项目库并交互输入root密码，遇到已有库/账号或环境文件会停止；不要在当前环境重复运行。`python -m app.sync_database --backup <新备份路径> --report <报告路径>`只向迁移后全空的目标库插入，不会覆盖已有业务数据；它不是双向持续同步工具。

## 5. Git与验收协作

初始检查发现Git根目录位于项目上一级，同时包含另一个项目；本项目目录自身原先没有.git。现已在本目录建立独立仓库，origin仍指向用户提供的远端，分支接续origin/main的初始提交。原上一级仓库未修改。本项目内运行`git rev-parse --show-toplevel`应返回当前项目目录。

用户规则：每完成一个可演示功能阶段 → 自动检查及文档更新 → 用户验收 → 明确通过后commit、push。验收前不提交、不推送。验收阶段推到对应分支，是否合并main由用户决定。

M1已验收并推送提交ca55e79到codex/m1-deferral-workflow。M2已验收并推送f9332ca到codex/m2-retake-workflow；M3已验收并推送2ebf1dd到codex/m3-arrangements-grades。M4分支codex/m4-assistance-reminders以此为基线，用户于2026-11-29明确验收通过并授权提交推送。未自动合并main。

提交建议：`feat: implement deferral application and approval workflow`。每次只暂存本阶段源码、文档、锁文件和迁移；检查`git diff --cached`，排除密码、数据库、上传材料、缓存和日志。保留原始研究文档作为需求来源；如后续需公开仓库，应由用户确认材料公开范围。

技术栈已按用户确认切换FastAPI。旧Java源码、pom和旧测试说明保留于忽略目录`.runtime/legacy-springboot-0.1`，不参与启动、检查或提交；当前正式后端是backend/app、migrations和tests。旧H2数据未自动迁移，因为仍处于演示阶段；如果将来需要保留旧业务记录，必须另做数据迁移和核对。

## 6. 排错

- Python版本不足：设置`$env:PROJECT_PYTHON='Python 3.12+解释器绝对路径'`再启动脚本；不要使用系统Python 3.11安装本项目依赖。
- 首次依赖下载失败：检查网络/仓库配置，保留原始错误；不随意降低版本或关闭TLS校验。
- 登录403：刷新页面重新获取CSRF；检查前后端是否使用同一域名和Vite代理。
- 有会话但无列表：检查账号所属院系与授课关系，不能为排错扩大权限。
- 考试已过：这是截止规则生效，调整演示开课数据需记录；不能从前端绕过。
- 数据表不存在：在backend执行`uv run --locked python -m app.manage upgrade`，不要用create_all绕过迁移。
- 当前基础资料数据库版本为0005；M4历史版本为0004；M3历史版本为0003，M2为0002。开发脚本会升级后幂等添加学期、基础课表及3个演示重修班，不覆盖原有申请、成绩、审核或通知。升级前MySQL备份在.runtime/backups/m1-before-m2.sql。
- 历史0001/0002/0003的SQLite备份不能直接按当前0005模型导入：先保留原件，在副本上执行迁移，再用同版本源/目标调用同步；版本不一致会拒绝，不覆盖目标数据。
- pytest或esbuild被沙盒限制：保留错误，通过工具授权运行指定检查；不关闭系统安全设置。

## 7. M3数据库与验收

升级前停写并备份业务库和材料；本地M2升级备份为忽略文件.runtime/backups/m2-before-m3.sql。M3仍通过dev.ps1执行幂等upgrade和seed-demo，不注入考试或成绩。0003扩展状态约束，SQLite迁移连接临时关闭外键并在提交前检查、最后恢复；MySQL DDL不能假设整体回滚。有M3成绩或安排时降级会拒绝丢弃学业证据，须按维护流程恢复核验过的备份。详见12文档。

完整验证命令仍为scripts/check.ps1 -Database both；浏览器隔离验收必须等待自动测试完成并停止测试库服务后再重跑测试。API_PROXY_TARGET可为单独的Vite进程指向8081，不修改主5173→8080代理。正式成绩在考试与成绩→成绩档案查看，原课程表分数保留。

## 8. M4巡检与配置

.env.example新增REMINDER_SCHEDULER_ENABLED=true、REMINDER_INTERVAL_SECONDS=60（5–3600）。M4验收时dev.ps1升级至0004；当前启动会升级至0005，lifespan自动启动站内提醒扫描，运行页可检查最近成功、失败和AUTO记录。程序化测试默认不启后台任务；临时验收环境必须显式选择测试库。暂停通知用规则中的remindersEnabled，关闭整进程调度用环境参数，二者含义不同。

升级前私有备份.runtime/backups/m3-before-m4.sql，旧22表逐列指纹已核对一致。0004初始化系统默认规则；空目标导入只允许替换精确的初始v1配置元数据，真实业务表或已修改配置不覆盖。M4验收当时通用基础资料维护和原生XLSX尚未实现；当前已补齐并待独立验收，详见16文档。

隔离浏览器数据准备脚本scripts/prepare_m4_acceptance.py只接受本地retake_management_test且拒绝已有申请；须在自动测试结束后运行。脚本制造100小时旧节点，仅作虚构边界样例，不代表实际观察了100小时，更不能改业务库时间。15文档记录本次浏览器结果。

### 隔离重验步骤

以下命令均从项目根目录运行，前提是本地依赖已安装、忽略文件backend/.env.mysql-test已配置MYSQL_TEST_DATABASE_URL，目标只能是本地retake_management_test。先停止旧的8081/5174测试服务。重新运行MySQL回归会清空专用测试库现有验收数据；保留证据后再执行，不需要停止主8080/5173服务。

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check.ps1 -Database mysql
.\backend\.venv\Scripts\python.exe .\scripts\prepare_m4_acceptance.py
.\backend\.venv\Scripts\python.exe .\scripts\serve_m4_acceptance.py
```

最后一条命令保持运行，在8081提供测试API；启动脚本在导入应用前校验目标，默认强制关闭自动巡检，避免抢先发送。它不清库、不准备数据；准备脚本若提示已有申请，应检查是否漏跑回归或还开着旧服务，不手工删除业务库。生成的动态申请ID见.runtime/m4-acceptance-fixture.json。

另开一个PowerShell终端，从根目录启动专用前端：

```powershell
$env:API_PROXY_TARGET = 'http://127.0.0.1:8081'
Push-Location frontend
try { npm run dev -- --port 5174 } finally { Pop-Location; Remove-Item Env:API_PROXY_TARGET }
```

访问http://localhost:5174/（使用localhost，与主站127.0.0.1分开Cookie），演示账号及密码与主站相同。新准备的数据在默认规则下，admin第一次手动巡检应发送3、抑制0，立即第二次发送0、抑制3；若此前已巡检或启用过自动任务，这组首次计数不再适用。学生20240002、teacher01、admin分别核对选课、审核、安排提醒，admin查看归档82.25分的统计。其余步骤按14文档。

验证自动扫描时，在运行测试API的终端按Ctrl+C停止，仅重启服务，不重新准备数据：

```powershell
.\backend\.venv\Scripts\python.exe .\scripts\serve_m4_acceptance.py --scheduler
```

刷新校级运行页，应出现AUTO及最近成功；启动立即扫描一次，此后每60秒，前两次手动已发送的3项应受24小时重复间隔抑制。测试后退出账号，关闭测试页面，并在两个测试终端按Ctrl+C。自动测试期间不要同时运行这些测试服务；当前本轮证据已保留，直接再次准备会因已有申请而拒绝。仅重启已有样例时，直接运行serve_m4_acceptance.py和5174前端命令即可，不执行回归清理或prepare；当前基础资料补齐阶段为用户验收保留5174/8081运行，自动巡检关闭。

## 9. 基础资料与原生XLSX

M4已验收推送d84a7af，当前codex/m4-master-data-xlsx、应用0.6.0、迁移0005待独立验收。升级前私有备份.runtime/backups/m4-before-master-data.sql，原28表旧列指纹一致；启动/双库回归及隔离重验命令不变。原生XLSX由Python标准库实现，不增加运行依赖；密码重置会撤销当前账号全部会话。完整保护及操作步骤见16，测试见17。

## 10. 完善性补齐（0.7.0/0006）

本轮仍在codex/m4-master-data-xlsx，用户验收前不提交推送。启动前执行后端manage的数据库升级至head（见前文迁移命令）；不可仅替换代码而不升级。主库和验收库升级前分别备份，0006旧列指纹和最终结果见22。测试只允许retake_management_test，完整回归时停止8081验收API，结束后恢复验收数据再升级；不能边提供验收服务边清测试库。

最新5174验收流程见21。旧第8节的M4首次发送3条为历史样例口径，不适用于新增分级预警样例；当前实际计数按22记录。自动巡检默认关闭，手动扫描便于核对重复抑制。XLSX使用标准库，无新增运行依赖；真实Excel/WPS打开验证与独立解析验证应分别记录，不能混称。
