# Lab3 会话交接：已完成工作与下一步

**2026-09-28 重测后最新状态：**用户随后要求重测，再要求 Render 使用旧结果、直接完成简洁报告。Local / AWS 已测 C=1/4/8/16，分别在 C=16 因错误率 10.50% / 19.08% 停止，C=32 跳过。后台 Render 已在 C=8 错误率 24.78% 后自行停止，无剩余测试进程。最新 [作业主报告](m3-report.md)采用本次 Local / AWS 与 M2 Render 基线，不包含趋势图；本轮 Render 原始记录单独保留。全部重测证据在 [retest-20260928](results/retest-20260928/)。Local 日志出现 Supabase `EMAXCONNSESSION`（session mode pool_size 15），与此前 AWS 的应用端 QueuePool 等待超时不同。临时本地服务已关闭，测试会话已退出，AWS 压测后健康检查正常。CLI 登录已过期，此次公网压测未依赖 CLI，也未新增资源或启用详细监控。后续运行 retest.py 默认只测 Local / AWS，需显式 --targets 才会测 Render。以下同日“未新增压测”段落属于较早历史。

**2026-09-28 更新：**老师明确接受 AWS，用户要求复用现有结果、不新增压测。现已将 M2 Local / Render 历史基线与 M3 AWS / Render 测量汇总为 [作业主报告](m3-report.md)，标注并发档位和日期差异，不把缺失档位当作实测。原报告保留为资源监测补充实验。此次仅整理本地文件，没有查询或修改 AWS 资源；9 月 23 日的运行状态与余额不是今日实时值。

**2026-09-23 最新状态：** AWS 三档压测、CloudWatch/OS 双层监测、Render 对照及诊断题已写入 [实验报告](results/load-20260923/REPORT.md)。C=250 触发应用连接池超时，已通过 SSM 重启恢复；EC2 按用户要求保持运行，详细监控已恢复 basic。以下旧交接条目保留历史背景，其中“压测尚未运行”等说法已过时。

记录日期：2026-09-22。目标：将 Campus Pulse 从原 Render 部署迁移到 AWS EC2，继续使用现有 Supabase PostgreSQL，完成 lab3 的多阶段压测和双层资源监测。

## 后续会话更新（2026-09-22）

最新进度：用户已确认并实际创建 t4g.small + 8 GiB，公网 http://3.145.34.242，实例 i-0890ea882b0d73626。部署过程、资源及验收以 [DEPLOYMENT.md](DEPLOYMENT.md) 为准。用户明确要求验收后保持运行，方便现在查看。以下“等待确认/未创建”条目是此前阶段历史，不得据此重复创建资源。正式多阶段压测尚未运行。

- 用户确认 help_level=MEDIUM，已写入 AGENTS.md。
- 用户随后要求仅使用免费额度并尽量保留余额，不升级 Paid。已在 LAUNCH-PLAN 新增 t4g.small 免费试用 + 8 GiB gp3 备选，尚未确认创建；需选择 ARM64 镜像、验证依赖。优惠条件见方案文档，不能继续默认执行旧 t3.micro 配置。
- AWS MCP 实际调用已验证成功；当前运行接口为 run_script，operation_name 使用 PascalCase（例如 DescribeInstances）。下文“尚未验证 MCP”是此前交接历史。
- us-east-2 没有 EC2 / SSM 托管实例；默认 VPC、子网及公网路由已检查。
- 项目 FREE / ACTIVE，剩余额度 100 USD，到期 2027-03-22。
- 再次验证：14 tests passed；本地 PostgreSQL 只读连接成功。
- 已准备 [具体创建方案与费用](LAUNCH-PLAN.md)，等待用户确认新实例创建；没有创建资源、传输凭据或运行远程压测。
- 新迁移包 `/tmp/campus-pulse-aws-20260922-preflight.tar.gz`，29 个白名单文件；SHA256 `b3567d181ff9a6c882e678f72f9284bd2e4adc3cc6b494246e12f59cd66581af`。此后仅更新交接记录，不影响包内应用文件；包不包含创建方案或本交接文件。
- 接下来用户确认 LAUNCH-PLAN 后创建并部署；采用 SSM 管理，需验证加密文件传输方式，不能直接套用原先要求 SSH 私钥的传输命令。

## 为什么建议新建会话

AWS 官方 Toolkit 安装说明要求安装完成后新建会话，以加载新安装的 skills、MCP 配置和项目规则；不是 AWS 登录失败，也不是需要重新开始项目。

截至本次交接，当前上下文已经出现新安装的 AWS skills，但可调用工具列表尚未出现 AWS MCP 工具。AWS CLI 已能正常认证，可以继续用 CLI 工作；如需要 MCP 工具，重新打开会话后检查是否加载。不要仅凭安装成功就声称 MCP 调用已验证。

官方安装说明：https://raw.githubusercontent.com/aws/agent-toolkit-for-aws/refs/heads/main/setup-instructions/setup.md

## 已完成：项目检查与修复

已阅读 lab3 下两份原始 Word 文档。其 Azure/Django 示例不适用于当前 AWS/FastAPI 项目，原文保留作业参考，实际部署用本目录 Markdown 和配置文件。

| 项目 | 已完成内容 |
|---|---|
| 并发注册 | 相同邮箱并发注册的唯一约束冲突返回 409，避免已复现的 500 |
| 并发点赞 | 同一用户同时点赞同一帖子保持幂等，避免已复现的 500 |
| 输入校验 | 昵称、帖子先去首尾空白再校验长度，纯空白返回 422，编辑同样生效 |
| 测试隔离 | 测试在导入应用前强制 SQLite，并替换启动阶段 engine，不再访问真实数据库 |
| 压测脚本 | 并发范围扩大为 1–250；默认 GET /health 无需 token；业务路径仍要求 token，除非显式 --no-auth |
| 数据库 readiness | /health 保持服务存活检查；/ready 执行 SELECT 1，数据库异常返回不含凭据的 503 |
| 数据库连接 | psycopg 关闭自动 prepared statements，以兼容 Supabase transaction pooler；连接超时 10 秒 |
| 部署预检 | python -m app.check_db 检查 PostgreSQL 连接，拒绝 SQLite，只读、不输出连接凭据 |
| AWS 配置 | systemd 使用 app.main:app、统一 .venv、单个 Uvicorn worker、127.0.0.1:8000；Nginx 反向代理 |

重要文件：

- `app/api.py`、`app/schemas.py`、`app/database.py`、`app/main.py`、`app/check_db.py`
- `tests/conftest.py`、`tests/test_regressions.py`、`tests/test_load_driver.py`
- `m2/m2-tools/load_baseline.py`
- [完整部署与压测说明](README.md)
- [迁移执行单](MIGRATION.md)
- [systemd 配置](deploy/campus-pulse.service)、[Nginx 配置](deploy/nginx.conf)、[部署验收脚本](deploy/verify.sh)
- [迁移打包脚本](package_release.py)

## 已完成：验证与数据库排查

- 最近一次回归结果：**14 passed**，有一条 Starlette/httpx 弃用警告；尚未处理该依赖警告。
- 本地真实 HTTP 短时冒烟测试使用 5、50、250 的并发参数，均无请求错误。这不是持续 60 秒的容量验证，也不证明达到稳定 250 个同时在途请求。
- `git diff --check` 通过；验收 shell 脚本通过 `bash -n`。
- 最初 Supabase 连接池返回 tenant/user not found，用户同时观察到 Supabase 内部迁移失败日志；当时不能确定根因，不能认定 .env 文件本身损坏。
- 用户报告恢复后，重新运行 `python -m app.check_db`，实际返回 **OK: PostgreSQL connection succeeded (read-only check).** 无需因为旧报错重新修改已恢复的连接字符串。
- 以上数据库成功仅代表本地当时的连接，EC2 出站网络和连接仍需在目标机验证。

## 已完成：迁移包

已生成本机临时文件：

- `/tmp/campus-pulse-aws.tar.gz`
- `/tmp/campus-pulse-aws.tar.gz.sha256`
- SHA256：`86b9611ee07b6ed666b2b41d19ad3ab7978b6d6020c565d1accbd078605e307f`

包包含当时工作目录的应用修复、测试、部署配置等，共 29 个文件。已检查不包含 `.env`、SQLite 数据库、SSH 私钥和虚拟环境。该包生成于 Toolkit 安装及本交接文档之前；不是当前完整仓库快照。`/tmp` 文件可能被系统清理；如代码更新或包丢失，用新的输出文件名重新打包，脚本拒绝覆盖已有包。

`.env` 需要通过单独的 SSH 通道传输，具体命令见迁移执行单。应用继续使用现有 Supabase 数据，不需复制本地 SQLite 或重复 seed。

## 已完成：AWS Agent Toolkit

用户明确选择：

- AWS experience：**The new AWS experience**
- 项目区域：**us-east-2**
- CLI profile：**lab3**

安装和验证结果：

- Linux 用户目录安装 AWS CLI **2.37.0**；命令路径 `/home/fupei/.local/bin/aws`。
- `uv`、`curl` 已存在，AWS 下载地址网络检查成功。
- `aws login --region us-east-2 --profile lab3` 成功。
- `aws sts get-caller-identity --profile lab3` 成功；身份详情和凭据不写入本文。
- `aws configure agent-toolkit --yes --region us-east-1 --profile lab3` 成功。
- 安装 24 个默认 AWS skills；工具目录查询成功，返回 107 个可用 skills。
- Codex skills 位于 `~/.agents/skills/`；Claude Code skills 位于 `~/.claude/skills/`。
- Codex `~/.codex/config.toml` 和 Claude Code `~/.claude.json` 已配置 `aws-mcp`，并添加 `AWS_MCP_PROXY_PROFILES=lab3`；修改前已保存带时间戳备份。
- 项目根目录新增 `AGENTS.md`、`CLAUDE.md`，包含 new AWS experience 官方规则。
- Toolkit 服务端点使用 `us-east-1` 是安装说明的要求，**不改变项目默认区域 us-east-2**。
- 官方说明登录凭据有效期为 12 小时，可在 90 天内续期而无需重新浏览器认证；继续工作时先检查凭据是否仍可用。

**安装和 CLI 认证已验证；AWS MCP 实际调用尚未验证。此次没有创建 AWS 云资源、没有部署应用，也没有运行远程压测。**

## 工作区状态与用户偏好

- 所有本次修复和新增文件仍在本地工作区，尚未 commit 或 push。
- 初次检查前，`README.md`、`app/static/index.html`、`docs/M1-evidence.md` 已有用户改动；不要覆盖或撤销。本次仅在 README 增加 AWS 文档入口，未修改后两者。
- 用户希望中文、简洁明了的沟通。已有授权：修复发现的问题、准备 AWS 迁移、配置 Agent Toolkit。
- 不要重复索要已经给出的 profile、区域或 AWS experience。
- 尚未查询 EC2 清单，不知道用户是否已有实例、系统版本、SSH 用户或可用密钥。
- 后续可以先用已认证的 AWS CLI 查询现有 EC2，不必让用户手工抄写控制台能查询的信息。SSH 私钥是本地文件，不能从 AWS 重新下载已有私钥。

## 接下来按顺序做

1. 阅读根目录 `AGENTS.md` 和本交接文档。按实际任务读取 AWS skills；EC2 部署优先 `aws-compute`，保留 FastAPI + Supabase 架构，不改成无关的前端/serverless 迁移方案。
2. 检查 `lab3` 凭据和 `us-east-2` 下现有 EC2、网络与实例状态。检查项目 plan/费用约束。优先使用已有适用实例，不直接重复创建。
3. 确定目标实例及远程访问方式：系统、SSH 用户、IP、可用本地密钥，或可用的 SSM。现有部署模板假设 Ubuntu 24.04、ubuntu、/var/www/myapp；系统不匹配时先改模板。
4. 如需新建实例，先准备具体实例规格、磁盘、安全组和费用说明，再按用户授权范围执行。作业要求原为 Azure B1s 1 vCPU/1 GiB；AWS 实验应记录实际规格，不能宣称完全等价。
5. 根据最新代码生成迁移包或使用已提交的 Git 版本；当前直接 git clone 不会得到未提交的本地修复。保留既有服务和数据，独立传输 `.env`。
6. 依照 [MIGRATION.md](MIGRATION.md) 安装依赖、执行数据库预检、配置 systemd/Nginx；执行 `bash lab3/deploy/verify.sh`，再从公网验证。
7. 使用课程假账号验收登录、读写帖子、编辑、点赞、登出；检查重启后的服务自启动和数据持久性。HTTP 课程实验不使用真实个人密码。
8. 配置 OS 的 htop/nload 和 CloudWatch 图表，记录实例规格、worker 数、代码包哈希、监控粒度和时间。随后在本地压测 EC2：C=5/50/250、每轮 60 秒、轮间休息 30 秒。区分 /health 对照和带 token 的业务负载。
9. 保存 AWS 与 Render 对比结果，填写 README 中的指标表，完成 Word 文档要求的三道诊断题。现有 M2 历史结果保留，新的结果单独输出。
10. 自动部署流水线尚未实现。若沿用原 lab3 的自动部署要求，后续配置面向 AWS 的 GitHub Actions，验证依赖安装、重启和 readiness；不要误用原文中的 Azure secrets、Django 入口或 venv 路径。
11. 实验完成后与用户确定保留或停止哪些资源，记录 AWS 的费用管理方式，不照搬 Azure 的关机说明。

## 新会话可以直接使用的提示

> 阅读 lab3/HANDOFF.md、lab3/MIGRATION.md 和 AGENTS.md，继续完成 Campus Pulse 的 AWS EC2 迁移。AWS CLI profile 是 lab3，项目区域 us-east-2，new AWS experience。先检查登录和现有实例；保留工作区未提交修复及用户原有改动，不重复创建云资源。
