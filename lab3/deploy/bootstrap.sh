#!/usr/bin/env bash
# Run as root on a new Ubuntu 24.04 instance, via SSM.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
cloud-init status --wait
apt-get update -qq
apt-get install -y python3-venv python3-pip nginx curl htop nload openssl
install -d -o ubuntu -g ubuntu /var/www/myapp
install -d -m 700 /run/campus-pulse-transfer
# Only this temporary public certificate leaves the instance. The private key
# lives in tmpfs and is removed immediately after credential installation.
openssl req -x509 -newkey rsa:3072 -nodes -days 1 \
  -subj '/CN=campus-pulse-lab3-transfer' \
  -keyout /run/campus-pulse-transfer/key.pem \
  -out /run/campus-pulse-transfer/cert.pem 2>/dev/null
chmod 600 /run/campus-pulse-transfer/key.pem
uname -m
python3 --version
df -h /
echo 'Bootstrap completed.'
