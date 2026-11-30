# Campus Pulse：M2、Lab3 / M3、M4、M5、M6 作业要求与项目 Pipeline

本文根据仓库中的课程原始材料、实现代码、实验报告和结果文件整理。M2 有原始 Assignment、Measurement Guide 与 Inclass Prep；Lab3 有两份原始 Word 指导书；M5 有搜索实现与报告；M6 有原始 Worksheet、讲义与示例 SQL；**仓库未找到 M4 的课程原始题目，因此 M4 的要求依据现有设计、实现与报告归纳，不能当作教师原文或完整评分细则。** 截止日期以 Moodle 为准。

仓库更新基点：`52d8b23`。本文也纳入当前工作区尚未提交的 Lab3、M4 文件。所有实验数值都是历史记录，不表示当前线上状态。

## 1. 各次作业的关系

| 阶段 | 核心问题 | 改变的主要因素 | 主要产物 |
|---|---|---|---|
| M2：Baseline Performance | 当前系统能承受多少负载，最先卡在哪里？ | 并发、读写比例、API 托管环境 | 容量模型、事前预测、H/L 压测、资源证据、SLO |
| Lab3 / M3：IaaS 迁移与资源监测 | 换成自己管理的云主机后，性能和瓶颈如何变化？ | 托管平台、操作系统与部署方式 | EC2 部署、双层监测、三平台比较、诊断回答 |
| M4：Database Scaling | 数据量、查询涉及的表数与结果形态如何影响性能？ | 数据规模、查询形态、索引、并发 | 六类 API、数据生成器、查询计划、规模与并发实验 |
| M5：Search | 如何实现可用的搜索，命中数如何影响成本？ | 查询语义、命中量、排序、筛选与并发 | 全文索引、物化视图、API/UI、测试与搜索实验 |
| M6：Sharding | 分片能提高多少写容量，如何保持功能正确？ | 单库/双片、路由与跨片处理 | Worksheet、数据放置、写入对比、scatter-gather 与 outbox |

这些阶段继承 M1 的 Campus Pulse 社交应用：注册、登录、用户搜索、加好友、发帖、编辑、消息流和点赞。前端使用 HTML/CSS/JavaScript，后端使用 FastAPI，SQLAlchemy 连接 PostgreSQL。

## 2. 整个项目的 Pipeline

### 2.1 课程演进 Pipeline

```mermaid
flowchart TD
    A[M1：实现社交应用与 PostgreSQL 持久化] --> B[部署 Render + Supabase 基线]
    B --> C[M2：工作负载建模与事前瓶颈预测]
    C --> D[Hosted / Local 控制实验与资源采集]
    D --> E[瓶颈分析、SLO、容量模型修订]
    E --> F[Lab3 / M3：迁移 AWS EC2]
    F --> G[Nginx + systemd + Uvicorn]
    G --> H[客户端压测 + OS 监测 + CloudWatch]
    H --> I[Local / Render / AWS 对比]
    I --> J[M4：关系建模与六种查询 API]
    J --> K[隔离 schema 生成不同规模数据]
    K --> L[EXPLAIN / 索引实验 / HTTP 压测]
    L --> M[原始数据校验与报告]
    M --> N[M5：定义搜索文档、物化视图、GIN 索引]
    N --> O[搜索 API/UI、已知答案测试、命中规模实验]
    O --> P[M6：确认写瓶颈、Worksheet 与 owner 路由]
    P --> Q[S1 单库与 S2 双片写入对比]
    Q --> R[全局搜索与 Feed scatter-gather、目录、outbox]
    R --> S[正确性验收、读取测量与最终报告]
```

M5、M6 延续前面三个阶段，分别加入搜索与分片，详细要求和结果见第 6、7 节。当前 README 将 `app_sharded/` 定义为最新分片版本；`app/` 保留单数据库基线。阅读 M2–M4 时应采用当时的单数据库实验架构。

### 2.2 请求处理 Pipeline

```mermaid
flowchart LR
    A[浏览器 / curl / 压测客户端] --> B[Render 入口或 EC2 Nginx]
    B --> C[FastAPI / Uvicorn]
    C --> D[参数验证与 Bearer 会话认证]
    D --> E[业务 API 与 SQLAlchemy Session]
    E --> F[应用连接池]
    F --> G[Supabase PostgreSQL]
    G --> H[结果组装与 JSON 序列化]
    H --> A
```

登录时校验 Argon2 密码哈希，返回不透明 Bearer token；数据库只保存 token 的 SHA-256 哈希。受保护请求查询会话并校验用户。数据库 Session 在请求结束时关闭。

- `/health`：只检查 Web 进程，不查询数据库。
- `/ready`：通过 `SELECT 1` 检查数据库连通性，不代表完整业务正常。
- `/api/messages`：基线业务读取，包含消息、作者、点赞等数据处理。
- `/api/scaling/*`：M4 的显式一表、二表、三表查询。

### 2.3 部署与实验 Pipeline

基线部署：代码进入 GitHub → Render 使用 `render.yaml` 构建与启动 → 通过秘密环境变量连接 Supabase → 检查页面、健康接口和业务功能。

Lab3 实际部署：本地检查 → 白名单打包 → SHA-256 校验 → SSM 传输应用包与加密配置 → 安装依赖 → 数据库预检 → systemd 启动单 Uvicorn worker → Nginx 反向代理 → 公网业务验收 → 重启持久性验收。

**仓库没有实现 Lab3 指导书中的 GitHub Actions 自动部署工作流。** 实际发布包没有 `.git`，不能直接假定目标目录可执行 `git pull`；原始指导书中的 SSH/Gunicorn 示例也不等于本项目实际部署。

通用实验流程：明确假设 → 固定代码/数据/配置 → 预检 → 同步记录阶段时间 → 预热 → 正式测量并采集资源 → 排空与恢复 → 判断停止规则 → 保存原始 CSV → 汇总与绘图 → 分析瓶颈和混杂因素。

## 3. M2：Baseline Performance

### 3.1 原始目标与约束

把“注册用户数”转换成可检验的工作负载和容量结论，比较预测与实际结果。必须保持 `客户端 → API → PostgreSQL` 架构，不能为了更好看而添加缓存、队列、副本、CDN 或升级付费实例。

前置条件是完成 M1：公开 HTTPS 地址、API 邮箱密码登录、至少三个演示用户、已记录的接口。

### 3.2 必须提交的内容

1. **工作负载与容量模型**：在测量前完成 10K / 1M / 100M 注册用户表，明确活跃比例、每小时操作数、读写比、响应大小、写入大小及副本数。
2. **事前首个瓶颈预测**：一句话点名资源和可观测现象，附时间或提交记录。
3. **测量包**：逐请求 CSV、汇总、时间对齐的至少两种资源信号、截图或记录、复现命令。
4. **报告**：方法、H/L 表格、三张图、冷启动、瓶颈论证、SLO、预测差距、修订模型和混杂因素。

Moodle 提交仓库与公开应用链接；报告和原始数据留在同一个仓库中。

### 3.3 容量模型公式与本项目假设

```text
Peak RPS = 活跃用户数 × 每用户每小时操作数 / 3600
Write RPS = Peak RPS × 写入比例
In-flight = RPS × 平均延迟（秒）
Storage/day = 每日写入数 × 每次写入字节 × 副本数
Bandwidth = 各类操作 RPS × 对应响应字节 × 副本数，再求和
```

本项目假设峰值小时 10% 用户活跃，每活跃用户每小时 30 次操作，80% 读 / 20% 写；读响应约 30,000 B、写响应约 300 B、存储约 200 B/次写入；单副本，每天四个峰值等效小时。索引、WAL、备份与协议开销另计。

| 注册用户 | 活跃用户 | Peak RPS | Write RPS | 逻辑存储/天 | 响应带宽 |
|---:|---:|---:|---:|---:|---:|
| 10,000 | 1,000 | 8.333 | 1.667 | 4.8 MB | 200,500 B/s |
| 1,000,000 | 100,000 | 833.333 | 166.667 | 480 MB | 20.05 MB/s |
| 100,000,000 | 10,000,000 | 83,333.333 | 16,666.667 | 48 GB | 2.005 GB/s |

事前预测：Hosted API CPU 会先成为认证读取的限制，表现为吞吐趋平、P99 上升、CPU 上升，而数据库连接数保持有界。这是预测；实际证据不足以直接证明 Hosted CPU 已饱和。

### 3.4 必做实验与记录指标

| 项目 | 要求 |
|---|---|
| H：Hosted | M1 公网 API + 原 PostgreSQL |
| L：Local | 相同代码/提交运行在 localhost；优先使用与 H 相同的 PostgreSQL |
| 可选 C | 本地 API + 本地 PostgreSQL，不能替代 H/L |
| 冷启动 | 仅 H，空闲至少 15 分钟后请求一次 `/health`，单独记录 |
| Control | 热态 `/health`，并发 1–2 |
| Read | 认证列表/搜索；本项目为 `GET /api/messages` |
| Write | 拐点附近的认证创建/更新；本项目为 `POST /api/messages` |
| Mix | 拐点附近 80% 读 / 20% 写，固定 payload |
| 阶梯 | 至少 C=1/4/8/16；健康时再继续 C=32 |
| 每阶段 | 10 秒预热丢弃 + 60 秒测量 + 约 30–60 秒排空恢复 |
| 停止 | 错误率 >10%、P99 >5 秒，或主要为 429/502/503 |
| 重复 | 重复停止前一档或最后健康档；异常差异不能靠平均掩盖 |

每次稳态实验必须记录 offered load、成功 RPS、P50/P95/P99/max、错误率、读写比、响应大小，以及至少两种 API CPU、API 内存、数据库连接数、数据库 CPU 信号；可见时记录磁盘 I/O。H/L 结果必须分开。

### 3.5 仓库结果与结论

测量日期为 2026-09-09 UTC，基线提交 `8f0d1bd`。

| 代表阶段 | 成功 RPS | P99 | 错误率 | 含义 |
|---|---:|---:|---:|---|
| H read C=4 | 7.401 | 798.36 ms | 0% | Hosted 读取吞吐峰值附近 |
| H read C=16 | 6.051 | 3897.50 ms | 0% | 排队增加，吞吐未改善 |
| H read C=32 | 6.289 | 8384.65 ms | 0% | 因尾延迟触发停止 |
| L read C=16 | 31.167 | 724.58 ms | 0% | 本地吞吐开始接近平台 |
| L read C=32 | 31.274 | 1724.79 ms | 0% | 吞吐基本不变、尾延迟增加 |

Hosted 冷启动为 **32.624475 秒**，不混入热态百分位。Local CPU 从约 7% 升至约 80%，RSS 约 86–98 MiB；不能把它描述成 CPU 已 100% 饱和。远程数据库往返和连接池等待仍是可能原因。

实验提出的 SLO：登录后热态 `GET /api/messages`，在 60 秒窗口内 99% 请求不超过 4000 ms，错误率 ≤1%，排除冷启动。H 的 C=16 及重复阶段满足，C=32 不满足。

Little’s Law 校验：H C=4 时 `7.401 × 0.539042 ≈ 3.99`，与四个闭环客户端吻合。10K 模型预测 8.333 RPS，当前 Hosted 基线缺乏容量余量；1M/100M 的扩展方案只是后续设计讨论，未在 M2 实现。

### 3.6 文件与复现入口

- [原始 Assignment](../m2/m2-tools/CSCE553-001-202720_%20M2%20-%20Assignment%20_%20Home.txt)
- [M2 报告](../m2/m2-report.md)、[提交说明](../m2/README.md)
- `m2/m2-tools/login.py`、`seed_data.py`、`load_baseline.py`
- `m2/run_series.py`：阶段编排；`monitor_process.py`：进程资源；`plot_m2.py`：绘图
- `m2/results/`：预测、manifest、timeline、逐请求 CSV、汇总、截图与三张图

```bash
# 在已安装依赖、已获得有效测试 token 的前提下运行；使用新输出目录
python m2/run_series.py --series H \
  --base https://campus-pulse-csce553.onrender.com --out m2/results-rerun-H
# Local 应用的 DATABASE_URL 应连接同一个 PostgreSQL
uvicorn app.main:app --host 127.0.0.1 --port 8000
# 另一个终端
python m2/run_series.py --series L --base http://127.0.0.1:8000 \
  --out m2/results-rerun-L
```

## 4. Lab3 / M3：IaaS 迁移、双层监测与比较

### 4.1 原始要求与项目适配

原始迁移指导书要求 Azure Ubuntu 24.04 VM、Standard_B1s、SSH/HTTP、Python 虚拟环境、Nginx/Gunicorn、原 Supabase、GitHub 仓库访问、GitHub Actions SSH 自动部署、公网访问、重启自启动与停机成本管理。

第二份指导书要求云监测面板记录 CPU、Network In/Out、磁盘读写；OS 使用 `htop`、`nload`；本地脚本执行 C=5/50/250、每阶段 60 秒、间隔 30 秒；完成资源矩阵并回答三道诊断题。

项目记录注明教师已接受 AWS，因此实际采用：

| 原指导书 | 仓库实际 |
|---|---|
| Azure VM / Azure Monitor | AWS EC2 / CloudWatch |
| Django WSGI / Gunicorn 示例 | FastAPI / 单 Uvicorn worker |
| SSH 管理、入站 22 | SSM 管理，未开放 22 |
| Git clone 与 Actions 自动部署 | 白名单发布包经 SSM 部署，未实现 Actions |
| 原 Supabase 数据库 | 保持原 Supabase，无需迁移业务数据 |

不能把教师允许更换云平台推断为免除了所有原始步骤；自动部署这一项在仓库中仍没有实现证据。

### 4.2 实际环境与部署验收

历史部署配置：`us-east-2`，t4g.small、2 vCPU、2 GiB RAM、Ubuntu 24.04 ARM64、8 GiB 加密 gp3；Nginx 监听 80，Uvicorn 只监听 `127.0.0.1:8000`，systemd 管理服务。历史公网 IP 不保证仍有效。

部署验收包含：依赖与数据库只读预检、Nginx/systemd 检查、公网 `/health` 与 `/ready`、注册/登录/读写/编辑/重复点赞/退出，以及重启后的自动恢复和持久性检查。HTTP 演示使用课程假数据。

### 4.3 两组实验必须区分

**资源监测实验（2026-09-23）**采用 C=5/50/250；**主报告比较（2026-09-28）**采用 M2 阶梯 C=1/4/8/16，结合 M2 的 Render 历史数据。两组配置和数据时期不同，不能拼成同一条容量曲线。

资源监测实验应用池为 `pool_size=5`、`max_overflow=10`、30 秒池等待超时。客户端请求超时也是 30 秒。

| 指标 | C=5 | C=50 | C=250 |
|---|---:|---:|---:|
| 成功/尝试 | 699/699 | 1666/1666 | 0/500 |
| 成功 RPS | 11.582 | 27.055 | 0 |
| 平均延迟 ms | 430.973 | 1826.335 | 30027.135 |
| P99 ms | 509.74 | 2797.89 | 30034.29 |
| 错误率 | 0% | 0% | 100% |
| htop 单核 CPU 峰值 | 27.7% | 48.5% | 48.1% |
| htop 最大 RAM | 292 MiB | 295 MiB | 317 MiB |
| nload 入站峰值 | 未录得 | 1,088,841 B/s | 120,015 B/s |
| CloudWatch 最高分钟 CPU 点 | 14.92% | 23.88% | 2.68% |

C=250 数值表示客户端超时，原始状态码 `0` 不是 HTTP 500。C=5 的 nload 缺失不能编造补齐；同阶段 `/proc` 网卡采样可作为另一个口径单独报告。

### 4.4 三道诊断题的结论

1. **终端和云端为何不同步？** OS 约每秒采样，CloudWatch 使用分钟或五分钟汇总，另有发布延迟；瞬时峰值和分钟统计无法直接等同。网络分钟字节总量换算 B/s 要除以 60。
2. **第三阶段是否耗尽硬件？** 没有证据证明 CPU、RAM 或磁盘饱和；超时发生时 CPU 反而较低。
3. **最可能的限制？** 日志有 154 条 SQLAlchemy QueuePool 超时，支持应用连接池等待；同步处理线程排队也可能影响不查数据库的 `/health`。不能据此直接断言 Supabase 服务端连接上限已耗尽。服务重启后恢复。

### 4.5 三平台比较的代表结果

| 平台 | C=4 成功 RPS / P99 / 错误率 | C=16 成功 RPS / P99 / 错误率 |
|---|---|---|
| Local 重测 | 8.908 / 525.5 ms / 0% | 21.915 / 1653.4 ms / 10.50% |
| AWS EC2 重测 | 9.413 / 499.6 ms / 0% | 20.991 / 1310.3 ms / 19.08% |
| Render M2 历史 | 7.401 / 798.4 ms / 0% | 6.051 / 3897.5 ms / 0% |

Local/AWS 在 C=16 错误率超过 10%，未测 C=32。吞吐更高不一定代表服务更可靠。历史 Render 与后续重测存在日期、代码、网络及数据变化，不能把差异全部归因于主机。

### 4.6 交付清单与入口

- 云 VM 与可访问应用、服务/代理配置、数据库连接配置管理。
- 重启自启动与数据持久性证据。
- 客户端、OS、CloudWatch 的时间对齐结果、图表、原始文件。
- C=5/50/250 资源矩阵与三题回答。
- Local / Render / AWS 的性能比较及混杂因素。
- 原指导书要求的自动部署流程：当前未实现，应明确说明。

文件：[Lab3 README](../lab3/README.md)、[M3 主报告](../lab3/m3-report.md)、[部署记录](../lab3/DEPLOYMENT.md)、[监测补充报告](../lab3/results/load-20260923/REPORT.md)。部署脚本在 `lab3/deploy/`，编排/分析在 `lab3/run_load.py`、`aws_experiment.py`、`analyze_load.py`、`retest.py`；历史比较结果在 `lab3/results/`。

## 5. M4：Database Scaling

### 5.1 可从仓库确认的任务范围

M4 延续单 PostgreSQL 应用，设计一对多、多对多关系；实现查询一、二、三张业务表的单对象和列表接口；自动生成多种规模与非均匀分布的数据；用 HTTP 实验及 PostgreSQL 查询计划分析数据规模、索引、聚合和并发的影响。

由于缺少教师原始题目，以下是仓库实现范围与可核验交付，不应据此声称满足所有课程硬性要求。

### 5.2 数据模型

```mermaid
erDiagram
    users ||--o{ posts : authors
    users ||--o{ likes : gives
    posts ||--o{ likes : receives
    users ||--o{ sessions : authenticates
    users ||--o{ friendships : follows
```

`posts.author_id` 表示一对多；`likes` 表示用户和帖子多对多，唯一 `(user_id, post_id)` 防重复；`friendships` 是用户间有向多对多，禁止重复与自加好友。外键和唯一约束保护数据完整性。

### 5.3 六类核心 API

以下路径均以 `/api/scaling` 开头，均需 Bearer 认证。

| 类型 | 路径 | 业务表 | 查询与返回 |
|---|---|---|---|
| user-one | `/users/{id}` | users | 主键查单对象 |
| user-list | `/users?after=…&limit=20` | users | ID 升序 keyset 分页 |
| post-one | `/posts/{id}` | posts + users | INNER JOIN 作者，单对象 |
| post-list | `/posts?before=…&limit=20` | posts + users | ID 降序 keyset 分页 |
| stats-one | `/post-stats/{id}` | posts + users + likes | 作者 JOIN + 点赞 LEFT JOIN + COUNT |
| stats-list | `/post-stats?before=…&limit=20` | posts + users + likes | 三表统计分页 |

认证额外访问 `sessions`、`users`，计入 HTTP 延迟，但不计入“业务表数”。统计必须 `COUNT(likes.id)`，保留零赞帖子且每帖仅一条结果。列表实验固定 20 条，接口上限 100；帖子列表也支持 `author_id`。

补充接口 `/popular-posts?limit=20` 对全局点赞数聚合排序，区别于按索引取固定大小页面；最新报告已包含它的三组实验。

### 5.4 数据生成与隔离

使用固定随机种子、PostgreSQL COPY、独立 `m4_*` schema，保留原 `public` 数据；生成后推进 ID 序列并执行 ANALYZE。schema 隔离数据，**不隔离数据库算力和连接上限**。

分布假设：20% 用户产生约 80% 帖子，20% 热门帖子得到约 80% 点赞；最后 20% 帖子特意零赞；每用户十条不同的出向好友关系；发布时间跨度 150 天，正文长度接近。实际分布由 manifest 记录，不是现实用户统计。

| 数据集 | 用户 | 帖子 | 点赞 | 好友关系 | 表和原始索引 MiB |
|---|---:|---:|---:|---:|---:|
| small | 100 | 1,000 | 5,000 | 1,000 | 1.81 |
| medium | 1,000 | 10,000 | 50,000 | 10,000 | 11.88 |
| large | 10,000 | 100,000 | 500,000 | 100,000 | 105.68 |
| million | 20,000 | 200,000 | 1,000,000 | 200,000 | 209.23 |

million 为 **142 万条业务记录合计**，其中帖子 20 万条、点赞 100 万条；不是 142 万用户或帖子。medium 有数据和查询计划，没有正式 HTTP 压测。

### 5.5 M4 实验 Pipeline

```mermaid
flowchart TD
    A[新建数据集名称、schema 与输出目录] --> B[m4.seed：COPY 生成与验证数据]
    B --> C[保存 dataset.json 与私有 token]
    C --> D[m4.explain：执行真实业务 SQL 并记录计划]
    D --> E[m4.indexes：添加复合索引]
    E --> F[再次记录 EXPLAIN ANALYZE BUFFERS]
    F --> G[专用 API：DATABASE_SCHEMA 指向该数据集]
    G --> H[m4.load：预检、预热、测量、恢复、停止判断]
    H --> I[逐请求 CSV、阶段 JSON、环境记录]
    I --> J[m4.summarize：核对原始结果并生成汇总报告]
```

实验环境是 **本地 FastAPI → 远程 Supabase**，不是 EC2；单 worker、连接池 3、overflow 0。正式阶段为 10 秒预热、60 秒测量、30 秒恢复，请求超时 10 秒；错误率 >10% 或 P99 >5 秒停止。成功须 HTTP 200 且 JSON 形状/条数正确；RPS 使用包含排空在内的实际耗时，延迟包含失败。

最新报告合计 28 个阶段：small 16 组覆盖六类 API，large 三类列表各 C=1 共三组，million stats-list C=1/4/8/16/32/48 共六组，million popular C=1/2/4 共三组。**不是所有接口都完成了全部规模与并发的组合。**

### 5.6 关键结果与解释

| 实验 | 成功 RPS | P99 ms | 错误率 |
|---|---:|---:|---:|
| small stats-list C=1 | 2.628 | 384.78 | 0% |
| large stats-list C=1 | 2.394 | 419.72 | 0% |
| million stats-list C=4 | 6.827 | 860.78 | 0% |
| million stats-list C=8 | 6.826 | 1311.87 | 0% |
| million stats-list C=32 | 6.761 | 4838.49 | 0% |
| million stats-list C=48 | 0 | 10019.09 | 100% |
| million popular C=4 | 1.067 | 6277.14 | 0% |

固定大小的索引分页不必随总行数线性变慢；C=4 后吞吐约 6.8 RPS，继续加并发主要增加排队。C=32 虽无错误，P99 已接近五秒；C=48 共 288 次请求全部超时。全局热门聚合在更低并发就越过尾延迟阈值。

新增 `(author_id, id DESC)` 支持按作者分页，使用显式幂等索引迁移。三次 EXPLAIN 的中位执行时间：small 0.174→0.160 ms，medium 0.113→0.090 ms，large 0.097→0.096 ms。差异很小，不能宣称显著加速，更不能与约数百毫秒的 HTTP 延迟混为一谈。

实验跨 9 月 28 日、10 月 5 日和 10 月 14 日，网络、缓存、共享数据库负载均为混杂因素。HTTP 还包括认证、网络往返、池等待和序列化，不能仅用业务 SQL 执行时间解释。

### 5.7 复现入口与产物

```bash
# 使用新的 schema 和输出目录，保留已有结果
.venv/bin/python -m m4.seed --scale small --schema m4_small_new --out m4/results/small-new
.venv/bin/python -m m4.explain --dataset m4/results/small-new/dataset.json \
  --out m4/results/small-new/plans-before.json
.venv/bin/python -m m4.explain --dataset m4/results/small-new/dataset.json \
  --out m4/results/small-new/plans-after.json --add-index
DATABASE_SCHEMA=m4_small_new DATABASE_POOL_SIZE=3 DATABASE_MAX_OVERFLOW=0 \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8004
# 另一个终端；token 需有效且与 schema 匹配
.venv/bin/python -m m4.load --base http://127.0.0.1:8004 \
  --dataset m4/results/small-new/dataset.json \
  --token-file m4/.private/m4_small_new.token \
  --out m4/results/small-new/http --concurrency 1
```

文件：[M4 报告](../m4/m4-report.md)、[设计](../m4/design.md)、[复现说明](../m4/README.md)、[全部结果](../m4/results/all-results.md)、`m4/results/summary.csv`。实现位于 `app/m4_api.py`；数据、索引、计划、负载和汇总入口位于 `m4/`。

## 6. M5：Introduce Search Capability

### 6.1 任务范围与来源

为 Campus Pulse 增加用户可用、可测量的帖子搜索，沿用 PostgreSQL，不新增搜索服务。仓库报告引用课程的 “Recipe for Adding Search”，但未找到完整 M5 原始 Assignment；以下按实现和报告归纳，不能替代教师完整评分细则。

交付范围包括：定义搜索文档、反规范化、索引与刷新策略、搜索语法、筛选与排序、分面统计、API/UI 集成、访问控制、已知答案测试、控制命中数量的数据和性能分析。

### 6.2 搜索文档与用户能力

一个搜索文档对应一条帖子，物化视图 `search.post_search` 合并帖子、作者和点赞数。

| 角色 | 字段或能力 |
|---|---|
| 全文检索 | 正文权重 A，作者显示名权重 B；正文中的 hashtag 也可检索 |
| 筛选 | hashtag、作者 ID、创建时间下限 |
| 分面 | 当前文字查询匹配集的 hashtag 计数；在应用 tag 筛选之前计算 |
| 排序 | `ts_rank` 相关度或最新时间，以 ID 打破平局 |
| 展示 | 正文、作者、时间、点赞数，每页 20 条 |
| 查询语法 | AND、OR、短语、排除词、英文词干归一 |

例：`library exam` 要求都匹配，`"study group"` 匹配短语顺序，`origami or robotics` 匹配任一，`library -quiet` 排除词；`studies` 可匹配 `study/studying`。

入口为 `GET /api/search?q=&tag=&author_id=&since=&sort=&page=`。需要登录，q 长度 1–200，页码 1–50，tag 受格式限制。虽然精确总数可能超过 1000，公开 API 最多访问前 50 页，不表示所有匹配结果都能翻页访问。

### 6.3 搜索 Pipeline

```mermaid
flowchart TD
    A[posts + users + 点赞统计] --> B[物化视图 search.post_search]
    B --> C[正文与作者加权 tsvector + tags]
    C --> D[全文 GIN、tags GIN、时间 B-tree、ID 唯一索引]
    E[Supabase Cron 每五分钟刷新] --> B
    F[浏览器搜索框与筛选] --> G[FastAPI 认证、参数校验、绑定参数]
    G --> H[websearch_to_tsquery 与全文匹配]
    H --> I[相关度或时间排序、分页、精确总数]
    H --> J[另一条 SQL 计算 hashtag facets]
    I --> K[JSON 返回结果、total、facets、db_ms]
    J --> K
    K --> L[UI 显示结果、分页与分面按钮]
```

并发刷新采用 `REFRESH MATERIALIZED VIEW CONCURRENTLY`，ID 唯一索引是其前提。设计刷新间隔五分钟，因此搜索是最终一致的；正常调度下新帖子和点赞变化需等待刷新，刷新失败或积压时不能保证五分钟内可见。

SQL 使用绑定参数；search schema 对 Supabase 的 `anon/authenticated` 撤销访问，不通过 Data API 暴露。当前全部帖子对已登录用户公开；若引入私密帖子，需要在搜索查询中实现可见性约束，不能认为物化视图自动继承原表的行级权限。

### 6.4 数据、测试与测量方法

生成器使用 COPY 添加 2000 用户、10 万帖子和 20 万点赞；20% 用户生成约 80% 帖子，正文使用校园词汇与 hashtag，并植入精确数量的探针词。加上已有数据，历史搜索视图包含 103,347 条帖子，含索引约 57 MB。与 M4 的独立 schema 不同，该生成器向应用原业务表写入测试数据。

| 查询 | 命中数量 | 验证目的 |
|---|---:|---|
| `zeppelin` | 0 | 空结果 |
| `origami` | 3 | 极小结果 |
| `robotics` | 40 | 多页小结果 |
| `volleyball` | 400 | 中等结果及第十页 |
| `library` | 4000 | 大结果 |
| `campus` | 40,000 | 极大结果及两种排序 |

另有 AND、OR、短语、排除、作者名、tag 筛选，共 14 个场景。2026-11-03 UTC 历史实验每场景 C=1/4/8，总计 42 阶段，全部零错误。每阶段五秒预热、15 秒测量、三秒间隔，请求超时十秒。

链路为本地客户端 → 本地单 worker FastAPI → 远程 Supabase。`db_ms` 包含端点内搜索和分面两次 SQL 的网络耗时，不含完整请求认证等时间；EXPLAIN execution time 则只表示数据库内的搜索 SQL 执行时间。

已知答案测试覆盖短语顺序、词干、AND/OR/排除、作者名、零结果、筛选、非法参数与未认证请求。报告记载 15 个测试曾在本地 PostgreSQL 16 环境全部通过；当前未配置专用 PostgreSQL 的默认测试会跳过相应集成项。

### 6.5 代表结果与解释

| 场景 | 命中数 | 搜索 SQL EXPLAIN ms | C=8 RPS | C=8 P95 ms |
|---|---:|---:|---:|---:|
| zero | 0 | 0.06 | 14.83 | 556.5 |
| small | 40 | 0.22 | 14.88 | 534.3 |
| large | 4000 | 14.53 | 14.19 | 625.2 |
| tag-filter | 3605 | 19.19 | 8.47 | 1574.9 |
| huge | 40,000 | 194.23 | 7.24 | 1981.8 |
| newest-sort | 40,000 | 96.06 | 9.24 | 1255.4 |

多数小结果场景 C=1 的 P50 约 524–527 ms，远大于 SQL 执行时间，符合多次远程数据库往返主导的解释；tag-filter 等场景不属于这一窄范围。40,000 命中时，相关度计算、精确总数的 WindowAgg、临时磁盘写入和全匹配集 facets 增加数据库工作量。tag-filter 虽最终只匹配 3605 条，facets 仍需处理筛选前的 40,000 条。

这些数据支持大匹配集的数据库工作与排队显著增加；仅凭该延迟表不能独立证明数据库 CPU 已饱和。15 秒窗口、共享数据库、网络和缓存状态限制结论。

报告提出但本阶段未实施的优化包括减少数据库往返、限制精确计数、缩小排序工作集、减少 facets 重算和调整内存。报告中的跨 Region 部署建议仅是历史设想，不是本项目可直接执行的部署指令。

### 6.6 文件与复现入口

- [M5 README](../m5/README.md)、[完整报告](../m5/m5-report.md)、[42 阶段结果](../m5/results/summary.md)
- [搜索 SQL](../sql/m5_search.sql)、[Cron SQL](../sql/m5_cron.sql)、[搜索 API](../app/search.py)
- [数据生成器](../m5/seed_search.py)、[负载脚本](../m5/loadtest_search.py)、[测试](../tests/test_search.py)
- `m5/results/explain.csv`、`plans/`、`load.csv` 与 `meta.json`

```bash
# 先在专用实验 PostgreSQL 安装上述搜索 SQL 与 Cron SQL，配置 DATABASE_URL
# seed 会向业务表添加数据，应使用实验数据库
python m5/seed_search.py seed
python m5/seed_search.py refresh
python m5/seed_search.py counts
python m5/seed_search.py explain
uvicorn app.main:app --port 8000
# 另一个终端
python m5/loadtest_search.py --base http://127.0.0.1:8000 --conc 1,4,8 --duration 15
# PostgreSQL 集成测试使用可丢弃数据库
M5_TEST_DATABASE_URL=postgresql+psycopg://... pytest tests/test_search.py
```

## 7. M6：写入分片、跨分片读取与一致性修复

### 7.1 原始材料与任务要求

仓库包含课程 [Sharding Worksheet](../m6/m6-tools/sharding-worksheet.txt)、[讲义文本](../m6/m6-tools/lecture-scaling-writes-slides.txt) 和 [示例 SQL](../m6/m6-tools/sharding_setup.sql)。Worksheet 明确要求**先制定计划，再创建 Supabase 项目**：

1. 列出繁忙时段五种主要写操作、涉及 SQL 和频率，考虑一次用户动作的写放大。
2. 找到需要共同成功/失败的行的 owner，选择写入时已知、不可变、高基数的分片键。
3. 分析热点 owner、锁热点和应对办法；哈希不能拆开单个热点 owner。
4. 列出跨 owner 页面，选择复制、scatter-gather 或搜索索引；全局唯一值进入目录。
5. 为每张表写明位置、路由字段和新增字段；固定 64 buckets，两个 shards 各 32 buckets。

原表的开始前检查包含 UUID、owner 字段、owner 表的 shard check、最忙核心事务只访问一个 shard，以及教师/TA 签字。已填报告中的签字栏仍为空，不能据此声明已获签字。

实现还需证明数据库写入确为瓶颈、建立单库和双库可比实验，并解释收益、代价、正确性和分片后功能问题。

### 7.2 为什么需要新的实验基线

M2 的简单单行写入未证明数据库已饱和。M6 在独立 `m6` schema 扩展了写模型：发帖同时维护 hashtag、实时全文索引，以及作者本人和 40 位关注者的 Feed 副本。报告将典型发帖描述为约 46 行写入和索引维护。

S1 与 S2 都使用这个扩展模型、相同代码和种子；改变的是数据库数量。**M6 的数百 posts/s 与 M2 的原始消息 API，不是同一工作量、硬件或客户端配置，不能解释为纯分片带来的跨作业倍数提升。**

### 7.3 路由与数据放置

```text
owner UUID → md5 前 8 位取值 mod 64 → bucket_map → shard_n → 对应连接池
S1：0–63 全部在 shard_0
S2：0–31 在 shard_0，32–63 在 shard_1
```

| 数据 | 放置规则 |
|---|---|
| users、sessions | 用户所属 shard；会话 token 携带 shard 名 |
| posts、post_tags | 作者 shard |
| likes、comments | 帖子作者 shard，携带 author_id |
| following | 关注者 shard |
| followers | 被关注者 shard，作为另一侧关系 |
| feed_items | Feed 阅读者 shard，保留顺序与帖子引用 |
| outbox | 第一笔写入所在 shard |
| user_directory、bucket_map | shard_0，提供全局邮箱唯一性、登录、用户检索和桶映射 |

owner 表的 CHECK 拒绝写入属于其他 shard 的用户；帖子相关子表通过 owner 字段和复合外键与帖子同片。跨片用户引用无法依赖单库外键自动保护，需要应用逻辑与修复机制。

### 7.4 分片后读写 Pipeline

```mermaid
flowchart TD
    A[用户请求] --> B[认证与 owner / post bucket 路由]
    B --> C{请求类型}
    C --> D[单 owner：只查询目标 shard]
    C --> E[全局搜索与校园 Feed：并行查询各 shard]
    E --> F[合并排序、分页、汇总 total 与 facets]
    F --> G[部分 shard 失败：partial=true]
    C --> H[跨片写入：本地核心记录与 outbox 同事务]
    H --> I[立即投递第二笔写入]
    I --> J[失败后后台重试，幂等应用]
    J --> K[reconciler 修复单边关注关系]
```

没有跨两个数据库的原子事务；作者记录先提交，远端 Feed 副本或关注另一侧随后写入，因此跨片关系存在最终一致性窗口。

### 7.5 分片破坏了什么、如何修复

| 功能 | 问题 | 已实现修复 |
|---|---|---|
| M5 帖子搜索 | 旧单库物化视图看不到两片新帖子 | 各 shard 本地检索，并行 scatter-gather，合并排名/总数/facets |
| People search | 查询一片会漏另一片用户 | shard_0 全局目录保存显示名，trigram 索引与分页 |
| 校园最新 Feed | 单片最新帖子不是全局最新 | 各片取候选，按时间和 ID 合并 |
| 点赞/评论计数、本人是否点赞 | 页面帖子分散在两片 | 按作者 shard 批量并行取卡片数据 |
| 编辑后的 Feed | 复制正文会陈旧 | 副本只保存顺序，展示正文从作者 shard 读取 |
| 只凭帖子 ID 点赞 | 无作者 ID 无法路由 | 新 UUIDv8 帖子 ID 携带作者 bucket，旧 ID 查各片 |
| 关注和发帖 fan-out | 第二笔写入失败会遗失 | 事务 outbox、幂等投递、重试和关系 reconciler |
| 全局 total | 单片计数不完整 | 汇总各片计数；失败时标记 partial |

对第 p 页、每页 n 条，各片返回前 p×n 个候选后全局合并，以得到完整可用 shard 集上的精确页。作者筛选可裁剪为单片。某 shard 失败时只能提供部分结果；facet 列表被截断时也会标记近似。

### 7.6 写入测量方法

- API 与客户端在一台 32 核实验服务器；最终 API 六个 workers，每 worker 每 shard 最大池 32。
- 两个 Supabase Nano 项目位于同一 Region，历史记录为 us-west-2；每项目至多 192 个应用池连接，交易池映射到约 15 个数据库服务端连接。
- 相同 400 用户、16,000 条关注边、每用户会话；客户端使用不同用户，避免单 token 把负载全部路由到同片。
- 基本发帖阶梯 C=1/4/8/16/32/64/128/256，另有中间档和重复；五秒预热、30 秒测量，清理实验帖子/Feed 后恢复。
- 对比单独点赞、Feed 读取和 70/20/10 混合负载。停止条件沿用 M2，最终报告记录未触发。
- 每阶段每片采集 `pg_stat_activity` 等待事件、`pg_stat_database`、`pg_stat_wal`、`pg_stat_statements` 增量及主机 CPU。

早期两组测试被 API 池限制，保存在 `results-run1-apipool/` 和 `results-run2-api16x12/`；最终比较以 `m6/results/` 为准。

### 7.7 关键结果与瓶颈证据

| 项目 | S1 单库 | S2 双片 | 解释 |
|---|---:|---:|---|
| 发帖峰值 | 574 posts/s，C=64 | 744 posts/s，C=160 | 峰值约 1.30 倍；S2 P99 约 398 ms |
| 饱和阶段中位吞吐 | 501 posts/s | 700 posts/s | 约 1.40 倍，与峰值比是不同统计口径 |
| 低负载发帖 P50 | 78 ms | 153 ms | 第二片写入增加顺序往返 |
| C=128 点赞 | 1330 RPS | 1609 RPS | 约 +21% |
| C=128 Feed 读取 | 1571 RPS | 1636 RPS | 约 +4% |
| C=128 混合 | 1553 RPS | 1484 RPS | 约 −4%，不能声称全部负载都改善 |

单库高负载有约 14–15 个活跃 backend，`publish_post()` 从约 3.4 ms 增至 16.8–24 ms，出现 WALWrite/WalSync 等待；便宜的 Feed 读取仍达 1571 RPS，支持发帖路径数据库写入限制，而非 API 达到相同吞吐上限。只过滤 INSERT/UPDATE/DELETE 的统计会漏掉由 `SELECT publish_post()` 包装的写操作，必须检查存储过程时间。

双片没有达到两倍：一条帖子通常仍需两片各一次 commit，跨片 fan-out 保留了提交成本，且 400 用户分为 181/219，并非完美均衡。最忙 shard 决定容量。报告中的批量 fan-out、名人账号改读时合并、独立搜索服务等仍是后续建议。

### 7.8 跨片修复后的读取性能

补充读取实验使用 3000 条新增帖子、两个 API workers，每阶段 20 秒，不能与六 worker 写入实验混为一套配置。

| 路径 | C=1 P50 ms | C=8 P50 ms / RPS | C=32 P50 ms / RPS |
|---|---:|---|---|
| 单作者帖子 | 77 | 76 / 104 | 78 / 317 |
| 用户搜索 | 76 | 76 / 104 | 178 / 189 |
| 全局最新帖子 | 79 | 79 / 101 | 206 / 186 |
| 帖子搜索 | 83 | 83 / 95 | 245 / 161 |
| Home Feed | 152 | 152 / 52 | 295 / 107 |

并行 scatter 的等待接近最慢 shard，而非两片延迟相加。初版每片 BEGIN/SET/SELECT/COMMIT 四次往返耗时约 300 ms；将超时设置与查询放在一条网络消息后约 79–83 ms。Home Feed 先读帖子引用再取作者数据，需要两轮顺序往返。

报告记载 Supabase 端到端修复验收 24/24；桶正确性检查零错片行、各 32 桶，Python/SQL 对 2000 个 ID 的桶计算一致，错误桶插入被 CHECK 拒绝。这些是历史验证结果。

### 7.9 交付物、复现与限制

- [M6 报告 PDF](../m6/M6-sharding-report.pdf)，[报告源文件](../m6/report/main.tex)
- [已填 Worksheet](../m6/report/sections/worksheet.tex)，[十步实现](../m6/report/sections/steps.tex)
- [分片应用](../app_sharded/main.py)、[路由](../app_sharded/router.py)、[scatter](../app_sharded/scatter.py)、[outbox](../app_sharded/outbox.py)
- `m6/sql/`：分片 schema、目录、CHECK、增量修复 SQL
- `m6/shardctl.py`、`run_series.py`、`load_m6.py`、`read_paths.py`、`smoke_test.py`
- `m6/results/`：逐请求 CSV、阶段 JSON、数据库等待/主机指标、正确性、读取结果与汇总

```bash
# .env 中配置 SHARD_0_URL / SHARD_1_URL；先安装项目依赖
# 对已有数据使用增量迁移；不执行 setup 或完整重建压测
python m6/shardctl.py migrate --shards 2
m6/serve.sh 2 2 8602
# 另一个终端：对运行中的实验实例执行端到端业务检查，会产生测试写入
python m6/smoke_test.py http://127.0.0.1:8602 smoke-S2-new.json
```

完整重现实验入口为 `python m6/run_series.py --shards 1` 和 `--shards 2`，**会重建 m6 schema、生成数据并清理实验表**，仅适用于可丢弃实验数据库；不是日常更新命令。报告构建使用 `m6/report/build.py`、`build_reads.py` 与 LaTeX 工具。

限制包括 30 秒测量窗口、闭环客户端、均匀 40 关注者图、共享 Nano 硬件、两片 PostgreSQL 小版本差异，以及饱和重复阶段较大波动。目录仍集中在 shard_0；热点作者不能靠哈希拆分。改名、删号、全局唯一 handle 与第三片迁移还需跨片设计，报告中的灰度/影子读上线步骤是建议流程，不代表全部已执行。

## 8. 提交与阅读检查表

| 阶段 | 应能展示的证据 |
|---|---|
| M2 | 测量前模型与预测；H/L 必做负载；冷启动；原始 CSV；三张图；至少两种时间对齐资源；SLO；Little’s Law；修订模型 |
| Lab3 / M3 | 实际部署架构；启动/重启验收；双层监测；三阶段矩阵；三道诊断回答；三平台比较；自动部署实现情况说明 |
| M4 | 数据关系和六类 API；分布与规模 manifest；隔离数据；真实 SQL 计划；索引前后比较；实际负载矩阵；原始结果与限制 |

| M5 | 搜索文档、刷新与索引 SQL；筛选/排序/facets；API/UI；已知答案测试；控制命中数的数据、42 阶段结果与计划 |
| M6 | Worksheet、数据放置、数据库写瓶颈证据；S1/S2 原始对比；路由与 CHECK；跨片功能修复；outbox；正确性与读取验收 |

共同注意：秘密配置与私有 token 不应进入报告或 Git；SQLite 测试只能证明相应 API 行为，不能替代真实 PostgreSQL 的隔离、执行计划、数据规模和连接性能验证。

## 9. 仓库记录中的版本差异

- Lab3 的 `m3-report.md` 是主比较报告；`results/load-20260923/REPORT.md` 是高并发双层监测补充，两者都应保留。
- M4 的 `HANDOFF.md` 停留在 2026-10-05 的 19 阶段范围；部分 README/design 文字仍称 popular 未压测。较新的 `m4-report.md` 与结果文件已经包含 million 和 popular，共 28 阶段。本文按较新结果描述，并保留该文档不一致说明。
- M2/M3/M4 使用不同实验日期、连接池与数据设置，不能把 RPS 合并成单一系统的连续增长曲线。
- 更新后出现的 M5 搜索和 M6 分片属于后续实现；M2 禁止改变基线架构的要求不应被后来的分片设计覆盖。

- M5 报告仍写搜索功能只在 m5-search 分支、等待合入；当前 main 已通过 `bd3c860` 合入。仓库合入不等于已核验当前 Render 部署状态。
- M6 最终修订包含跨片功能修复；旧的 API 池受限测试和四次往返读取结果只作历史对照，最终写入和读取报告分别采用修正后的配置。
- M6 讨论中的约 17 posts/s 是将 M2 的 166.667 次写入/s 按约 10% 为发帖进一步拆分，不能误读为 M2 模型的总写入率。
