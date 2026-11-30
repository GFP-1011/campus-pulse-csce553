# EC2 创建方案（已确认）

检查日期：2026-09-22。用户已确认 t4g.small + 8 GiB 方案，开始创建和部署。

## 已选省额度方案

用户只想使用免费额度并保留余额，不授权升级 Paid 计划。

2026-09-22 核对 [EC2 官方 FAQ](https://aws.amazon.com/ec2/faqs/)：t4g.small 试用适用于新老用户和 Ohio 区域，截至 2026-12-31，每月合计 750 实例小时免费；仅覆盖实例基础费用，不覆盖磁盘、公网 IPv4、额外 CPU credits 等。

推荐备选为 t4g.small（2 vCPU / 2 GiB）、Ubuntu 24.04 ARM64、8 GiB 加密 gp3、standard CPU credits，仅实验/演示时运行。ARM 镜像及依赖兼容性已验证，实际采用下文 ARM64 AMI。报告应明确硬件与原作业示例不同。

按公网 IPv4 $0.005/h、gp3 $0.08/GB-month、730h/月估算：

| 配置（均为 8 GiB 磁盘） | 使用并保留磁盘 10h | 24h | 730h |
|---|---|---|---|
| t3.micro（Ohio Price List 已核对 $0.0104/h） | $0.16 | $0.39 | $11.88 |
| t4g.small（试用覆盖基础实例费） | $0.06 | $0.14 | $4.29 |

表中不包含详细监控、超额流量等费用；短时列假设磁盘也仅保留相同时长。若停机但整月保留 8 GiB 磁盘，磁盘约 $0.64/月。课程验收需要在线时再启动，结束后由用户决定保留/停止/删除。

以下完整配置已更新为用户批准的方案。

## 已验证

- AWS MCP 已加载，实际 STS、Free Tier、EC2、SSM 查询成功。MCP `call_boto3` 的 operation_name 使用 `DescribeInstances` 等 PascalCase 名称。
- 本地 profile `lab3` 默认区域为 `us-east-2`，所有实例与网络查询限定此区域。
- 项目为 FREE / ACTIVE，剩余额度 100 USD，到期时间 2027-03-22。可在 AWS Settings > Billing 查看额度及费用。
- 创建前没有 EC2 或 SSM 托管实例；现已创建 i-0890ea882b0d73626，详情见 DEPLOYMENT.md。
- 本地测试：14 passed，保留一条 Starlette/httpx 弃用警告。
- 本地及目标 EC2 数据库只读预检均成功。

## 实际创建配置

| 项目 | 配置 |
|---|---|
| 名称 | campus-pulse-lab3 |
| 用途 | 课程测试 web-server，FastAPI + Nginx，现有 Supabase |
| 区域 / 可用区 | us-east-2 / us-east-2a |
| 实例 | t4g.small，arm64，2 vCPU / 2048 MiB，按需、共享宿主机 |
| 镜像 | ami-03e774c3214166a53 |
| 镜像名称 | ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-arm64-server-20260904 |
| 镜像发布者 | Canonical 099720109477，Ubuntu 24.04，HVM / EBS；查询时 available |
| VPC | vpc-090fb6d8e7dfcfa4a |
| 公网子网 | subnet-0342ec67fd696054f（us-east-2a） |
| 路由 | 主路由表 rtb-0918c6dd3f252b68c，0.0.0.0/0 → igw-05a1fe1265de24626，active |
| IP | 自动分配公网 IPv4，无 Elastic IP |
| 安全组 | campus-pulse-lab3-sg（sg-01171687e53db2e77）；公网 TCP 80；22、443、8000 不开放；允许出站访问依赖和 Supabase |
| 管理访问 | SSM，角色与 instance profile 名称 campus-pulse-lab3-ssm，仅 AmazonSSMManagedInstanceCore；不创建 SSH 密钥 |
| 根磁盘 | /dev/sda1，8 GiB gp3，3000 IOPS / 125 MiB/s，AWS 管理密钥加密，终止时删除 |
| 其他磁盘 | 无；业务数据继续存于 Supabase |
| 元数据 | IMDSv2 required，hop limit 1 |
| CPU 积分 | standard；耗尽会限速，压测记录 CPUCreditBalance，避免误认应用瓶颈 |
| 监控 | 部署时 basic（5 分钟），正式实验前单独启用 detailed（1 分钟）并记录费用 |
| 终止保护 | 关闭（测试环境）；不会自动终止实例 |
| 应用 | ubuntu 用户，/var/www/myapp，.venv，127.0.0.1:8000，1 worker |
| 标签 | Name=campus-pulse-lab3、Project=CampusPulse、Environment=testing、WorkloadType=web-server、Owner=fupei、ManagedBy=Codex、CreatedDate=2026-09-22 |

AMI 和实例类型均返回 FreeTierEligible=true，但不能将其解释为不限时零费用。t4g.small 可在 us-east-2a/b/c 使用，实际容量仍以创建响应为准。此规格与原 Azure B1s 的 1 vCPU 不完全等价。T4g small 基线为每 vCPU 20%，每小时积累 24 CPU credits，网络最大突发 5 Gbps，不是持续带宽保证。

## 费用估算

以下为公开标价预算，未扣额度，按 730 小时估算；创建时以 Ohio 实际价格和账单为准。

| 费用项 | 参考单价 | 持续一个月 |
|---|---|---|
| t4g.small Linux（有效试用内） | 前 750h/月 $0 | $0 |
| 公网 IPv4 | $0.005 / 小时 | $3.65 |
| 8 GiB gp3 | 约 $0.08 / GB-month | $0.64 |
| 合计 | 约 $0.00588 / 小时（含磁盘摊销） | 约 $4.29 |

这是基础资源估算，未包含超出免费额度的流量、详细监控、日志或额外服务。SSM 管理角色不授予业务数据访问权限。停机后 EBS 仍收费；自动公网 IP 释放，重新启动可能变更。最终实验结束再确定保留、停止或清理资源。

价格参考：[EC2 T3](https://aws.amazon.com/ec2/instance-types/t3/)、[公网 IPv4](https://aws.amazon.com/vpc/pricing/)、[EBS](https://aws.amazon.com/ebs/pricing/)、[CloudWatch](https://aws.amazon.com/cloudwatch/pricing/)。

## 确认后执行

1. 复查实例清单避免重复创建；校验镜像与费用，创建安全组、SSM 角色和实例。
2. 初始化安装 Python、Nginx、htop、nload，验证 SSM 连通。
3. 传输当前工作区白名单迁移包；通过加密通道单独传输 .env，不将其置于 user data、SSM 命令正文或日志。
4. 在 EC2 运行数据库预检，配置 systemd/Nginx，执行 verify.sh、公网与业务验收。
5. 验证重启自启动，随后进行多阶段压测及监控记录。

管理通道使用 SSM；应用包传输、独立 CMS 加密配置传输及远程验收已完成，详见 DEPLOYMENT.md。

创建流程来源：AWS MCP retrieve_skill 的 `launching-ec2-instance-with-best-practices`，参考文件 `references/launch-ec2-instance-with-best-practices.md` 第 12 节明确要求用户确认后才能创建。当前提供的是 run_script 工具，替代旧流程中的 call_aws；其实际只读调用已验证。
