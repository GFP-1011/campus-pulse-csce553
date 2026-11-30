# Lab 3 补充实验：AWS EC2 双层资源监测与压测

实验日期：2026-09-23（表内时间均为 UTC）。老师已确认允许使用 AWS，本实验采用 AWS EC2 与 CloudWatch。作业主报告及 Local / Render / AWS 三平台汇总见 [M3 报告](../../m3-report.md)。本补充实验的被测业务是 Campus Pulse 的 `GET /api/messages`，数据库为现有 Supabase PostgreSQL。

## 环境与方法

- AWS 项目选定区域 `us-east-2`；实例 `i-0890ea882b0d73626`，`t4g.small`（2 vCPU、2 GiB），Ubuntu ARM64，公网地址 [http://3.145.34.242](http://3.145.34.242)，Nginx → 单个 Uvicorn 进程 → Supabase。部署包 SHA-256：`ef08bf5d541ced1ab1daf2fa99eee278eb475c5911380504b1b341f571cb8550`。应用端使用 SQLAlchemy `QueuePool`：`pool_size=5`、`max_overflow=10`、`pool_timeout=30s`。压测后只读检查了脱敏的数据库连接目标：Supabase shared pooler 主机、端口 `5432`，按 [Supabase 连接文档](https://supabase.com/docs/guides/database/connecting-to-postgres)对应 **session pooling**；此模式由连接配置确定，并非从延迟曲线反推。
- 客户端在本地运行同一版 [`load_baseline.py`](../../../m2/m2-tools/load_baseline.py)，每档先预热 10 秒，再正式测量 60 秒；并发数依次为 5、50、250，两档之间至少休息 30 秒。30 秒为单请求超时。使用课程测试账号的 Bearer token，仅读取数据。客户端摘要、每次请求原始记录和日志均保存在 [`aws-read/`](aws-read/)；令牌没有写入仓库。
- AWS 和 Render 的预检均返回 100 条消息、23,758 字节，相同的负载及消息 ID 哈希；详情见 [`preflight.json`](preflight.json)。Render 使用相同客户端、认证方式和路径，但其免费实例、HTTPS/Cloudflare 入口以及应用版本可能不同，比较结果不能单独归因于主机性能。
- 实验前创建 [CloudWatch 仪表板](https://console.aws.amazon.com/cloudwatch/home?region=us-east-2#dashboards/dashboard/CampusPulse-Lab3)，暂时启用 EC2 1 分钟详细监控。EC2 CPU/网络与 EBS 读写按 60 秒周期读取，CPU 积分按 300 秒周期读取。通过 SSM 在实例运行 `htop`、`nload` 和每秒一次的 `/proc` 采样；完整终端录制及采样见 [`os/`](os/)。实验后已恢复原来的基础监控；实例按要求保持运行。

## 三阶段结果

下表的 RPS 为**成功请求数 / 实际测量耗时**。平均和 P99 延迟包括失败请求；AWS 250 并发时，它们表示约 30 秒的客户端超时，并非成功响应耗时。`htop` CPU 是两条核心 CPU 条中的最高瞬时读数，不是两核合计；RAM 是 `htop` 内存条读数。CloudWatch 一栏是覆盖测量时间的 60 秒 `CPUUtilization Maximum` 数据点最高值，不是秒级峰值。

| 指标 | C=5 | C=50 | C=250 |
|---|---:|---:|---:|
| 成功/尝试 | 699/699 | 1666/1666 | 0/500 |
| Client RPS Success | 11.582 | 27.055 | 0.000 |
| 平均延迟 (ms) | 430.973 | 1826.335 | 30027.135* |
| P99 延迟 (ms) | 509.74 | 2797.89 | 30034.29* |
| 错误率 | 0% | 0% | 100% |
| `htop` 核心 CPU 峰值 | 27.7% | 48.5% | 48.1% |
| `htop` 最大 RAM | 292 MiB | 295 MiB | 317 MiB |
| `nload` 入站瞬时峰值 | 未录得† | 1,088,841 B/s (1,063 KiB/s) | 120,015 B/s (117 KiB/s) |
| CloudWatch CPU 最高分钟数据点 | 14.92% | 23.88% | 2.68% |

\* C=250 的 500 次请求全部在客户端 30 秒超时，原始状态码记作 `0`，不能当作服务器返回 HTTP 500。

† `nload` 录制因初次启动缺少 `HOME` 环境变量，到 C=5 结束后才恢复。因此 C=5 没有真实的 `nload` 峰值；同一网卡的每秒 `/proc/net/dev` 采样最高为 **473,857 B/s（463 KiB/s）**。C=50 和 C=250 的 `nload` 数值由真实终端录制中的 `Incoming Curr` 取阶段内最大值。`nload` 与 `/proc` 的采样时刻不同，C=250 的 `/proc` 瞬时峰值为 324,511 B/s，不应混作 `nload` 读数。

三档正式测量的 UTC 时间分别为 16:54:28–16:55:28、16:56:10–16:57:11、16:58:15–16:59:15。对应的主机每秒采样最大总 CPU 为 24.24%、45.32%、26.73%，`MemTotal - MemAvailable` 最大值为 449、452、475 MiB；此内存口径与 `htop` 的内存条不同。CloudWatch `NetworkIn` 的分钟总量最高分别为 18.90、39.40、1.66 MB；它是**每分钟字节数**，换算平均 B/s 要除以 60。对应 EBS `VolumeWriteOps` 最高分钟点分别是 110、67、144 次，均没有显示出持续磁盘饱和。测试期间 5 分钟 `CPUCreditBalance` 从约 399 升至约 400，未见 CPU 积分耗尽。

![客户端吞吐、P99 与错误率](performance.png)

![主机每秒采样与 CloudWatch CPU 对照](resources.png)

![CloudWatch 网络、EBS 和 CPU 积分](cloudwatch.png)

真实终端录制截帧：[`htop` C=5](htop-aws-read-c5.png)、[`htop` C=50](htop-aws-read-c50.png)、[`htop` C=250](htop-aws-read-c250.png)、[`nload` C=50](nload-aws-read-c50.png)、[`nload` C=250](nload-aws-read-c250.png)。截帧用于展示终端观察；表中的峰值根据整个阶段录制计算，而非仅凭某张截帧。

## 与 Render 的对照

| 平台/并发 | 成功/尝试 | 成功 RPS | 平均延迟 (ms) | P99 (ms) | 错误率 |
|---|---:|---:|---:|---:|---:|
| AWS C=5 | 699/699 | 11.582 | 430.973 | 509.74 | 0% |
| Render C=5 | 418/418 | 6.898 | 722.272 | 1094.92 | 0% |
| AWS C=50 | 1666/1666 | 27.055 | 1826.335 | 2797.89 | 0% |
| Render C=50 | 365/392 | 5.448 | 8141.289 | 16054.85 | 6.89% |

Render C=50 的 27 个错误均是 HTTP 500；P99 超过脚本的 5 秒停止阈值。因此没有继续对 Render 发起 C=250 业务请求。AWS 的 C=250 已 100% 超时并使服务暂时失去响应，继续向共用的 Supabase 数据库施压没有实验收益。Render 的原始数据见 [`render-read/`](render-read/)。这是一组短时观测，不代表两个平台的一般性能或完整容量曲线。

## 课后诊断题

**1. 终端峰值和云端图表为什么不同步？** `htop`、`nload` 和 `/proc` 约每秒从客户机内核读取一次；CloudWatch 的 EC2 详细监控按 60 秒发布与汇总，上传和查询还有延迟。一个短峰值可能被整个分钟的平均值稀释，阶段起止又跨分钟桶。因此终端峰值与分钟图点既不必同时出现，也不能直接比较同名“最大值”。图中的秒级 CPU 峰值与 CloudWatch 低得多的分钟值符合这个采样差异。

**2. 第三阶段是否耗尽 CPU 或内存？** 没有证据显示硬件耗尽。C=250 的每秒主机 CPU 峰值仅 26.73%，`htop` 单核峰值 48.1%，最高 RAM 317 MiB/约 1.79 GiB，CloudWatch 分钟 CPU 最高 2.68%。客户端 500/500 次超时后，`/health` 也曾在 10–12 秒内无法响应；故障表现更像请求在应用内部等待，而不是算力或 RAM 用满。

**3. 最可能的架构瓶颈是什么？** 服务日志在 C=250 后有 **154 条** SQLAlchemy `QueuePool limit of size 5 overflow 10 reached, connection timed out, timeout 30.00`，与客户端 30 秒超时吻合。单个 Uvicorn 进程的同步处理线程也会在大量等待数据库的请求下排队；`/health` 本身不查数据库却暂时无法服务，支持应用处理能力被占满的判断。证据可确认**应用端 QueuePool 等待**，但不能仅由此断言 Supabase 的 session pooler 达到了服务端连接上限，也不能排除远端数据库往返延迟和线程调度的共同作用。要进一步定位，可在隔离环境中分别测数据库连接占用时间及纯 `/health` 并发吞吐，避免继续冲击共用数据库。

## 恢复、成本与可复核数据

测试触发了脚本的停止规则（错误率 >10%、P99 >5 秒）。诊断时应用进程仍在，但健康检查超时；通过 SSM 重启 `campus-pulse`，未改动部署代码或连接池配置。重启后 `/health` 与 `/ready` 均返回正常；公网 `/health` 再次返回 HTTP 200。2026-09-23 实验结束时，实例保持 `running`，公网地址为 [http://3.145.34.242](http://3.145.34.242)，详细监控恢复为 `disabled`（基础 5 分钟监控）。当日查询 AWS 项目为 `FREE/ACTIVE`，剩余试用抵扣额 $99.97；这些是当日快照，不是之后的实时服务状态、余额或未来费用承诺。需要查看当前资源消耗，可到 [AWS Settings → Billing](https://settings.aws.com/) 核对。

可复算的输入：[`aws-read/summary.csv`](aws-read/summary.csv)、[`render-read/summary.csv`](render-read/summary.csv)、每请求 CSV、[`os/os.jsonl`](os/os.jsonl)、[`cloudwatch.json`](cloudwatch.json)、[`analysis.json`](analysis.json)。`htop`/`nload` 的原始 ANSI 和 timing 文件保留在 [`os/`](os/)；恢复与连接池错误计数见 [`after-c250.ssm.json`](after-c250.ssm.json)、[`recovery.ssm.json`](recovery.ssm.json)。由 [`analyze_load.py`](../../analyze_load.py) 生成统计和图片。
