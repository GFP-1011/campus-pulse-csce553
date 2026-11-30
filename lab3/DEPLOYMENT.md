# AWS EC2 部署记录

用户于 2026-09-22 批准省额度配置。实例创建于 2026-09-22 23:56:38 UTC；部署验收跨至 2026-09-23 UTC（纽约时间仍为 9 月 22 日）。

## 实际资源

| 项目 | 实际配置 |
|---|---|
| 网站 | http://3.145.34.242 |
| 实例 | i-0890ea882b0d73626，campus-pulse-lab3 |
| 区域 / 可用区 | us-east-2 / us-east-2a |
| 类型 | t4g.small，ARM64，2 vCPU / 2 GiB |
| 镜像 | ami-03e774c3214166a53，Canonical Ubuntu 24.04 ARM64 |
| 根卷 | vol-0d2555cd7a839d6e4，8 GiB gp3，加密，3000 IOPS / 125 MiB/s |
| 安全组 | sg-01171687e53db2e77，入站仅 TCP 80 |
| 管理 | SSM，campus-pulse-lab3-ssm 角色及 instance profile，仅 AmazonSSMManagedInstanceCore |
| 应用 | /var/www/myapp，ubuntu 用户，.venv，Uvicorn 单 worker，127.0.0.1:8000 |
| 入口 | Nginx TCP 80 |
| CPU credits | standard，压测须同时观察 CPUCreditBalance |
| CloudWatch | 当前 basic 5 分钟；2026-09-23 压测时暂启 1 分钟 detailed，实验后已恢复 |
| 元数据 | IMDSv2 required，hop limit 1 |
| 磁盘空间 | 安装后根文件系统约 6.8 GiB，可用约 3.9 GiB |

新建的只有上述实例、根卷、安全组、IAM role/instance profile；复用默认网络。未创建 RDS、NAT Gateway、Elastic IP、负载均衡器或 S3 bucket。项目保持 FREE / ACTIVE，创建前剩余额度为 100 USD；此值不是部署完成后的实时消费结算。

## 发布和凭据

- 部署包：`/tmp/campus-pulse-aws-20260922-deploy.tar.gz`，30 个白名单文件。
- SHA256：`ef08bf5d541ced1ab1daf2fa99eee278eb475c5911380504b1b341f571cb8550`。
- 远程副本：`/root/lab3-release/app.tar.gz`，哈希校验通过。
- 该包包含创建时的本地未提交应用修复；不含 `.env`、SQLite、SSH 密钥或虚拟环境。
- 后续本地新增的 smoke_http.py 和部署报告不在该包内，不影响应用内容。
- 通过 SSM 传输白名单应用包。数据库配置在本地用临时公钥进行 OpenSSL CMS 加密，只有密文进入 SSM 命令，目标机解密后保存为 ubuntu 所有、0600 的 `.env`。临时私钥只在实例 `/run` 中生成并在安装后删除，没有传出。
- Supabase 继续沿用现有数据，没有重新 seed。
- 实际安装依赖清单保存在远程 `/root/lab3-release/requirements-installed.txt`。

## 验收

- ARM64 / Python 3.12 的依赖 wheel 预检成功，目标环境 pip check 通过。
- EC2 实例、系统及 EBS 状态检查通过。
- EC2 PostgreSQL 只读预检、systemd、Nginx 配置、应用直连 readiness 和 Nginx readiness 均通过。
- 公网 `/ready` 返回 `status=ok, database=ok`。
- 课程假账号注册、退出、登录、读取帖子、发帖、编辑、重复点赞均通过。
- 假账号创建了一条明确标注为 Lab3 automated deployment check 的帖子（ID 3345），用于重启持久性验收；未修改既有用户帖子。
- 重启前后 boot ID 已变化；服务自动恢复、帖子/编辑/点赞/会话持久性通过，退出后旧 token 返回 401。重启期间曾短暂返回 502，随后自动恢复为 200。验收结果见 [结果目录](results/deployment-20260922/)。

HTTP 演示仅使用课程假账号。正式多阶段压测、CloudWatch 分钟级采集、Render 同条件对比及诊断题现已完成，见 [实验报告](results/load-20260923/REPORT.md)；本节部署验收本身不能当作容量结果。

## 访问和省额度管理

用户明确选择验收后保持运行，方便立即查看；不要擅自停止或删除。

网站：[Campus Pulse](http://3.145.34.242)。管理入口：[EC2 实例](https://us-east-2.console.aws.amazon.com/ec2/home?region=us-east-2#InstanceDetails:instanceId=i-0890ea882b0d73626)。控制台选择 Connect → Session Manager；命令行连接需要本地 Session Manager plugin：

```bash
aws ssm start-session --target i-0890ea882b0d73626 --region us-east-2 --profile lab3
```

实例没有 SSH key pair，也没有开放 22，不要使用 MIGRATION.md 的直接 SSH 示例。

如用户之后要求停机，执行 StopInstances；停机保留磁盘和应用，下次公网 IP 可能变化。8 GiB gp3 保留费用按参考标价约 $0.64/月，运行时公网 IPv4 另约 $0.005/小时。t4g.small 每月前 750 实例小时的试用截至 2026-12-31，具体条件见 [创建方案](LAUNCH-PLAN.md)。费用及额度在 AWS Settings > Billing 查看。不升级 Paid。
