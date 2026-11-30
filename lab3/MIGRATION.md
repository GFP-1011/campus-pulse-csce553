# 本次 AWS 迁移执行单

**实际部署已改用 SSM**，实例、发布包和加密传输记录见 [DEPLOYMENT.md](DEPLOYMENT.md)。下文保留为直接 SSH 部署参考，当前实例没有 SSH key pair，也未开放 22。

适用：新建 Ubuntu 24.04 EC2，SSH 用户 ubuntu。其他系统先调整用户、安装命令和 systemd 配置。完整配置及监测说明见 [README.md](README.md)。

## 本地准备

在仓库根目录：

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m app.check_db
python3 lab3/package_release.py --out /tmp/campus-pulse-aws.tar.gz
```

迁移包包含当前工作目录的代码（包括尚未提交的修复）、测试、依赖列表和部署配置。打包采用文件白名单，不包含 `.env`、SQLite 数据、虚拟环境、Git 历史、历史实验结果或 SSH 密钥。输出已存在时拒绝覆盖，重新打包请使用新文件名。

本次迁移继续连接同一个 Supabase，因此无需复制本地 `campus_pulse.db` 或重新 seed。不同部署共享同一套业务数据。

## 传输到新 EC2

将下面示例中的私钥路径和 IP 替换为真实值。SSH 首次连接时核对主机指纹。

```bash
scp -i /path/to/key.pem /tmp/campus-pulse-aws.tar.gz /tmp/campus-pulse-aws.tar.gz.sha256 ubuntu@EC2_PUBLIC_IP:~/
ssh -i /path/to/key.pem ubuntu@EC2_PUBLIC_IP
```

在 EC2 上运行：

```bash
sha256sum -c campus-pulse-aws.tar.gz.sha256
sudo apt update
sudo apt install python3-venv python3-pip nginx curl htop nload -y
sudo install -d -o ubuntu -g ubuntu /var/www/myapp
tar -xzf campus-pulse-aws.tar.gz -C /var/www/myapp
cd /var/www/myapp
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

不要将此新机流程直接用于覆盖已有其他应用的目录或 Nginx 配置。

另开一个**本地**终端，在仓库根目录通过 SSH 传输 `.env`，不将凭据写进命令参数或迁移包：

```bash
ssh -i /path/to/key.pem ubuntu@EC2_PUBLIC_IP 'umask 077; cat > /var/www/myapp/.env' < .env
```

## 启动和验收

回到 EC2：

```bash
cd /var/www/myapp
.venv/bin/python -m app.check_db
```

只有预检成功才继续。以下配置使用单个 Uvicorn worker，首次启动会创建缺失的应用表。

```bash
sudo cp lab3/deploy/campus-pulse.service /etc/systemd/system/campus-pulse.service
sudo systemctl daemon-reload
sudo systemctl enable --now campus-pulse
sudo cp lab3/deploy/nginx.conf /etc/nginx/sites-available/default
sudo nginx -t
sudo systemctl enable nginx
sudo systemctl restart nginx
bash lab3/deploy/verify.sh
```

从本地检查公网访问：

```bash
curl --fail http://EC2_PUBLIC_IP/ready
```

浏览器验证现有账号登录、已有数据读取、发帖、编辑、点赞与登出。服务器重启后再次执行 `verify.sh` 和公网检查，确认服务自动恢复。以上验收完成后再进行 5/50/250 并发实验。

迁移包安装不包含 `.git`，不能直接使用 `git pull` 更新；后续可重新传包，或另行建立 Git checkout 再配置自动部署。实验记录注明代码包 SHA256，便于重现。

## 当前验证范围

本地数据库只读连通性和隔离回归测试可在迁移前验证；EC2 的出站数据库访问、Nginx、systemd、安全组与公网可达性必须在真实主机验证。不要将本地成功视为 EC2 已部署成功。
