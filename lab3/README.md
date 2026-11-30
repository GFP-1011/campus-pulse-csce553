# Lab3 — AWS EC2 部署与监测

作业主报告见 [M3：AWS IaaS 部署与 Local / Render 性能比较](m3-report.md)，采用 2026-09-28 的 Local / AWS 重测及 M2 Render 历史基线，包含简洁指标表和连接池诊断。旧的三阶段压力测试、监测图表与诊断题保留在 [资源监测补充报告](results/load-20260923/REPORT.md)。老师已确认接受 AWS。继续管理实例时参考 [部署记录](DEPLOYMENT.md) 和 [会话交接](HANDOFF.md)。

实际已部署的 AWS 实例与访问方式见 [部署记录](DEPLOYMENT.md)：t4g.small / Ubuntu 24.04 ARM64，使用 SSM 管理，未开放 SSH 22。以下通用 SSH 示例不直接适用于该实例。

本项目是 FastAPI。原始 Word 文档保留作为作业要求参考；当前改用 AWS EC2，以下配置假设 **Ubuntu 24.04、登录用户 ubuntu、代码目录 /var/www/myapp**。如果使用 Amazon Linux，需要调整包管理器、用户和服务组。

## 1. 安装与数据库预检

在 EC2 安全组开放 HTTP 80，SSH 22 限定为自己的来源地址；应用的 8000 端口只监听回环地址。通过 SSH 登录后：

```bash
sudo apt update
sudo apt install python3-venv python3-pip nginx git htop nload -y
sudo install -d -o ubuntu -g ubuntu /var/www/myapp
git clone YOUR_REPOSITORY_URL /var/www/myapp
cd /var/www/myapp
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
nano .env
.venv/bin/python -m app.check_db
```

如果已经克隆，直接进入现有目录，不要再次 clone。`.env` 应在 `/var/www/myapp/.env`。从当前 Supabase 项目的 **Connect** 面板重新复制连接字符串，不要复用失效项目的 URL 或自行猜测 pooler 主机、项目标识。密码中的 URL 特殊字符需要百分号编码。

EC2 长驻进程可以使用 session pooler；只有具备 IPv6 连通性时才使用需要 IPv6 的 direct URL。使用 transaction pooler 时，本项目已为 psycopg 关闭自动 prepared statements。连接参数包括 10 秒连接超时。连接字符串按服务要求配置 SSL（例如 `?sslmode=require`）。

`python -m app.check_db` 只运行 SELECT 1，不创建表、不输出连接凭据；失败时停止部署，修正 `.env` 后重试。此检查只能验证连接，表创建权限由应用启动验证。

## 2. 启动 FastAPI 与 Nginx

使用项目已依赖的 Uvicorn，由 systemd 管理；不使用 Word 文档中的 Django WSGI 入口。小实例先固定为一个 worker，便于比较测量结果；修改 worker 数时记录配置。所有虚拟环境路径统一为 `.venv`。

```bash
sudo cp lab3/deploy/campus-pulse.service /etc/systemd/system/campus-pulse.service
sudo systemctl daemon-reload
sudo systemctl enable --now campus-pulse
sudo cp lab3/deploy/nginx.conf /etc/nginx/sites-available/default
sudo nginx -t
sudo systemctl enable nginx
sudo systemctl restart nginx
curl --fail http://127.0.0.1/health
curl --fail http://127.0.0.1/ready
```

浏览器打开 `http://EC2_PUBLIC_IP`，再验证登录、发帖、编辑、点赞。实验 HTTP 链路会明文传输密码和 token，仅使用课程假账号；面向真实用户前配置 HTTPS。

故障排查：`sudo systemctl status campus-pulse`、`sudo journalctl -u campus-pulse -n 100 --no-pager`。日志可能包含数据库标识，分享前需脱敏。

更新已部署代码：

```bash
cd /var/www/myapp
git pull --ff-only
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.check_db && sudo systemctl restart campus-pulse
curl --fail http://127.0.0.1/ready
```

如果后续配置 GitHub Actions，请使用 AWS 主机对应的 SSH secrets，并执行上述目录、`.venv` 和 `campus-pulse` 服务命令。仓库目前没有自动部署工作流。

## 3. 压测：本地运行，目标为 EC2

脚本已支持 1–250 并发。`/health` 不查询数据库，作为服务层对照；`/ready` 查询数据库但不包含业务查询。分析应用/数据库瓶颈应使用 `/api/messages`，且 Render 对比必须使用相同路径、数据规模、并发、时长和脚本版本。

在本地仓库根目录执行；先通过登录 API 获取课程测试账号 token：

```bash
BASE_URL=http://EC2_PUBLIC_IP
read -r -s -p 'Test account bearer token: ' M2_TOKEN
export M2_TOKEN
RUN_DIR="lab3/results/aws-$(date -u +%Y%m%dT%H%M%SZ)"
for C in 5 50 250; do
  python3 m2/m2-tools/load_baseline.py --base "$BASE_URL" \
    --path /api/messages --concurrency "$C" --duration 60 --warmup 10 \
    --label "aws-read-c$C" --out-dir "$RUN_DIR" --raw || break
  sleep 30
done
unset M2_TOKEN
```

独立运行服务层对照（不需要 token）：

```bash
python3 m2/m2-tools/load_baseline.py --base http://EC2_PUBLIC_IP \
  --path /health --no-auth --concurrency 5 --duration 60 \
  --out-dir lab3/results/health --label health-c5 --raw
```

脚本输出包含 `rps_success`、`mean_ms`、`p99_ms` 和 `error_rate`。`error_rate` 是 0–1 比例，填写作业百分比时乘 100。测量结束会等待在途请求，因此实际 `duration_s` 可能超过 60 秒；RPS 使用实际耗时，延迟包含失败请求。脚本的 STOP RULE 目前仅输出提示；上述循环不会因该提示自动停止，应观察结果再决定是否中断后续阶段。每轮含 10 秒 warmup，记录时间时将其与正式测量分开。

## 4. AWS 双层监测

- OS：用两个 SSH 窗口分别运行 `htop` 和 `nload`，记录 CPU 峰值、RAM 和网络入站峰值。
- CloudWatch：记录 EC2 `CPUUtilization`、`NetworkIn`、`NetworkOut`；EBS 存储使用对应卷的读写指标。网络字节量不能直接当 bytes/s，需要除以统计周期秒数。
- EC2 basic monitoring 为 5 分钟粒度，detailed monitoring 为 1 分钟。60 秒实验用 5 分钟图表难以区分阶段，需记录监测粒度、UTC 时间和所用统计量；终端瞬时峰值不应与云端周期平均值直接等同。

| 指标 | C=5 | C=50 | C=250 |
|---|---|---|---|
| RPS Success | | | |
| Average Latency (ms) | | | |
| P99 Latency (ms) | | | |
| Error Rate (%) | | | |
| htop Max CPU % | | | |
| htop Max RAM | | | |
| nload Peak Traffic In | | | |
| CloudWatch Max CPUUtilization | | | |

回答原始监测文档的三道诊断题时，用 CloudWatch 替换 Azure Monitor，依据实际数据解释延迟、硬件使用率及连接池/进程/网络瓶颈。

本次实测表已填写在 [实验报告](results/load-20260923/REPORT.md) 中，保留此空表供下次独立实验使用。

## 5. 本地回归检查

```bash
.venv/bin/python -m pytest -q
```

测试会强制使用隔离 SQLite，不读取真实数据库连接进行测试；PostgreSQL 实际连通性需在目标 EC2 执行预检。测试覆盖并发重复注册/点赞、空白输入和数据库 readiness 失败。

参考：[Uvicorn deployment](https://www.uvicorn.org/deployment/)、[Supabase connection options](https://supabase.com/docs/guides/database/connecting-to-postgres)、[Supabase prepared statements](https://supabase.com/docs/guides/troubleshooting/disabling-prepared-statements-qL8lEL)、[AWS CloudWatch monitoring periods](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/cloudwatch_concepts.html)。
