# 基础资料管理与原生XLSX测试记录

应用0.6.0；整理日期2026-11-29。M4已验收并推送d84a7af300712193a96110a1b5024c0e9e5a27af。本次位于codex/m4-master-data-xlsx，待用户独立验收，未提交推送。

## 1. 回归结果

统一执行：`powershell -ExecutionPolicy Bypass -File .\scripts\check.ps1 -Database both`。

| 检查 | 结果 | pytest/构建显示用时 |
| --- | --- | --- |
| SQLite完整M1–M4及资料/XLSX | 198通过，0失败/错误/跳过 | 314.87秒 |
| MySQL完整M1–M4及资料/XLSX | 198通过，0失败/错误/跳过 | 318.19秒 |
| vue-tsc及Vite | 通过，统一脚本退出0 | 构建7.34秒 |
| SQLite局部复验 | 6通过，19项未选择 | 8.53秒 |
| MySQL局部复验 | 6通过，19项未选择 | 7.94秒 |
| Ruff、git diff --check | 通过 | — |

相较M4的171项，每库新增27项，参数化按pytest项数计。首次197项/库完整通过后，补充“教师停用与首次开班并发”保护及用例，再跑本表198项/库完整回归。随后对课程停用后学生新增选项过滤、XLSX长名称行高调整及其断言进行每库6项局部复验，选择条件为`tests/test_master_data.py -k "disabled_course or xlsx"`。完整回归396次执行，加局部12次，共408次本表测试执行，不把未选择项目计作通过或跳过。

JUnit原件位于忽略的.runtime，后续可能覆盖；本轮计数、时间和时间戳快照见[regression-summary.json](assets/master-data-xlsx/regression-summary.json)。仍有Starlette/httpx测试适配器弃用提示、Vite主包大于500KB警告（主JS约1.06MB），未影响通过；资料模块异步包约14.14KB。未据此宣称性能目标或百人并发压测达标。

## 2. 自动测试范围

| 领域 | 实测覆盖 |
| --- | --- |
| 权限与输入 | 学生/教师/院系不能读写基础资料及审计；校级写需CSRF；分页、空白、范围、小数、角色和密码长度校验 |
| 维护闭环 | 院系/课程/学期新增、修改、停用恢复、版本递增、无变化/旧版本409；无物理删除API |
| 账号与会话 | 新账号登录；停用撤销旧会话并拒绝新登录；恢复保留密码；重置撤销旧会话、旧密码失败、新密码成功 |
| 审计隐私/事务 | 创建/更新/重置前后值不含密码或哈希；证据插入失败时资料写入回滚 |
| 身份与历史 | 用户账号/角色/院系固定，课程代码固定；已引用课程学分及学期名称/周数保护 |
| 职责 | 当前账号、最后同职责教务、已有课程教师、未办结申请学生不能停用；启用用户存在时院系不能停用 |
| 并发 | 两个旧版本编辑仅一成功；停用新教师与首次开班不能同时成功 |
| 资料应用 | 停用课程/学期拒绝新增重修/开班；新增选项过滤；原课程历史仍可查 |
| XLSX | ZIP/XML包、两工作表、真实数值和百分比、归档0分、空分母留空；与统计口径一致，无公式节点 |
| 文本与范围 | 用户可改文本以inlineStr保存，公式样式文本不执行、非法XML控制字符清除、长名称提高行高；跨院XLSX拒绝 |
| 升级 | 含82.25归档成绩的0004→0005旧列保留；非初始维护状态/审计证据拒绝降级 |
| 既有功能 | 登录/材料/缓考审核、重修资格/开班/容量/冲突、排考、成绩修订/归档、规则/提醒/统计/同步等完整回归 |

密码重置、并发竞争、故障回滚及直接越权以API/数据库测试为证据。浏览器只读打开创建/重置密码表单，没有在浏览器填写或提交新密码，不把这部分宣称为人工浏览器闭环。

## 3. 主库保护

升级前停止主后端，用项目账户生成私有备份.runtime/backups/m4-before-master-data.sql（47063字节），临时连接配置用后删除，未使用或保存root密码。旧列逐表指纹位于m4-business-fingerprints.json；0005升级后原28张表的旧列、原记录全部一致。新增is_enabled/version初始化true/1，新增维护审计表为空。

浏览器验收后再次核对26张原表全部旧列均未变，排除会因正常登录及自动巡检改变的auth_sessions/reminder_runs；主库维护审计0条、规则仍v1、通知仍7条。新院系、课程、学期、姓名纠错及7条维护证据只在retake_management_test。详见[browser-summary.json](assets/master-data-xlsx/browser-summary.json)。

## 4. 实际浏览器操作

2026-11-29，先完成所有MySQL自动测试，再按04文档准备隔离数据、启动localhost:5174→8081→retake_management_test，自动提醒关闭。未与测试库清理并行。样例为虚构缓考#295/#296、重修#287已归档82.25、#288待选班；100小时节点为合成数据，不是实际等待观察。

| 操作 | 页面实测 |
| --- | --- |
| 主站只读检查 | 5173/8080能加载0.6入口与原8个账号，均启用/v1；没有维护主库资料 |
| 院系新增、更名、停用 | 新增“验收演示学院”v1；更名停用为v2；按关键词和停用筛选只显示1条 |
| 院系恢复与审计 | 恢复v3；操作审计3条，展开显示isEnabled=false/v2→true/v3及原因、账号31和时间 |
| 课程、学期新增 | QA900“隔离验收专题课”2.5学分；新学期18周，均正常保存 |
| 与开班联动 | 开设重修班表单的课程及学期下拉实际出现上述新值；只检查选项，未提交新班级 |
| 用户维护 | 查看创建表单四类角色及新院系；编辑20240003时账号/角色/院系禁用；姓名纠错v2后恢复v3，保留两条审计 |
| 密码表单 | 只读打开重置窗口，显示旧会话失效说明与新密码/原因字段，取消，未改演示密码 |
| 校级统计/XLSX | 页面缓考2、重修2、归档1、通过率100%/分母1、均分82.25；实际点击下载并通过下载接口保存retake-statistics.xlsx |
| 院系范围/应用筛选 | dept01无基础资料入口，院系选项禁用，XLSX链接固定departmentId=1；填2099日期未应用时链接不变，应用后含带+08:00的createdFrom，0样本且率/均分“—” |
| 教师/学生 | teacher01及20240001均无基础资料入口、无聚合统计Tab；后端403另有自动测试 |
| 结束清理 | 浏览器error级日志为空；测试账号退出、临时标签关闭并停止测试服务；随后为用户验收按相同隔离配置重启8081/5174，自动提醒关闭，主站保持可用 |

部分浏览器输入/等待工具返回超时，随后按当前可见状态和实际HTTP响应核对结果，没有据“尝试点击”直接判成功，也未重复产生维护记录。默认浏览器约321×454，未设置尺寸覆盖。本次只验证基本控件和数据流程，不宣称完整移动端兼容。

## 5. 文件与排版核对

从页面链接实际保存的C:\Users\33828\Downloads\retake-statistics.xlsx已复制为[statistics-sample.xlsx](assets/master-data-xlsx/statistics-sample.xlsx)，4832字节。先通过ZIP/XML单元测试，再用独立openpyxl读取器验证：

- 工作表为“统计汇总”“筛选与口径”；无公式、宏或外部链接生成代码。
- C5=2、E5=2、I5=1、J5=1；K5为数值1.0、格式0.00%，L5为数值82.25。
- 首表冻结A5，筛选A4:L6；样本合计/分组、成绩分布和页面一致。
- 空分母、0分、公式样式纯文本、长名称行高由局部测试覆盖；实际样本包含非空82.25分。

读取摘要见[xlsx-readback.json](assets/master-data-xlsx/xlsx-readback.json)。两表用只读openpyxl/Pillow预览检查中文、列宽、行高、数字及说明，未编辑或回存下载文件；预览为近似文件排版，不是Excel/WPS截图。

本轮IAB截图接口无法捕获图像，保留实际浏览器可访问性树文本证据。Artifact Tool在当前工具环境无法配置其工作簿服务；独立读取和预览使用上述替代。尝试打开本机WPS时窗口最小化且自动化恢复受阻，未在WPS/Excel桌面引擎完成打开检查，也未绕过输入保护。因此不宣称桌面Excel/WPS、所有版本、打印或多浏览器兼容已通过；用户验收时应实际打开文件核对。不能把下面预览图当作浏览器截图或桌面引擎实测。

![原生XLSX样例的独立读取预览，非Excel/WPS截图](assets/master-data-xlsx/xlsx-summary-preview.png)

## 6. 证据与验收入口

| 证据 | 文件 |
| --- | --- |
| 完整及局部JUnit快照 | [regression-summary.json](assets/master-data-xlsx/regression-summary.json) |
| 测试审计、主库保留核对 | [browser-summary.json](assets/master-data-xlsx/browser-summary.json) |
| 实际审计前后值页面 | [audit-browser.txt](assets/master-data-xlsx/audit-browser.txt) |
| 账号与重置表单只读页面 | [account-form-browser.txt](assets/master-data-xlsx/account-form-browser.txt) |
| 统计与XLSX链接页面 | [statistics-browser.txt](assets/master-data-xlsx/statistics-browser.txt) |
| 院系日期/空分母页面 | [department-browser.txt](assets/master-data-xlsx/department-browser.txt) |
| 师生入口计数 | [role-browser.json](assets/master-data-xlsx/role-browser.json) |
| 实际下载工作簿/独立读回 | [工作簿](assets/master-data-xlsx/statistics-sample.xlsx)、[读回](assets/master-data-xlsx/xlsx-readback.json) |
| 两表近似排版预览 | [汇总](assets/master-data-xlsx/xlsx-summary-preview.png)、[口径](assets/master-data-xlsx/xlsx-basis-preview.png) |

写操作验收地址http://localhost:5174/，按[16文档第7节](16-master-data-xlsx.md#7-用户验收)验证基础资料、会话、引用保护与XLSX；当前保留本轮隔离样例且服务已重新开启。主地址http://127.0.0.1:5173/用于只读检查原数据，主库没有注入归档测试成绩，无样本时空统计正确。服务关闭后的重启及完全重置样例见04文档；已有样例不必重复清库或准备。

本次代码和文档等待用户独立验收后再提交推送。仍未交付原课程开课/原选课导入、职责移交、身份变更、生产完整恢复演练、压测及多平台兼容验证。

文档已按doc-coauthoring进行独立读者复核并修正：旧M4验收状态、姓名修改与停用/重置会话的区别、两种Cookie环境的验收步骤，以及隔离写入口和服务重启说明；最终只读复核通过，本地文档链接检查无断链。
