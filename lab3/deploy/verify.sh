#!/usr/bin/env bash
# Run on the VM after deployment; exits nonzero if a check fails.
set -euo pipefail
cd /var/www/myapp
.venv/bin/python -m app.check_db
sudo systemctl is-active --quiet campus-pulse
sudo nginx -t
curl --fail --silent --show-error --max-time 15 --retry 5 --retry-connrefused --retry-delay 2 http://127.0.0.1:8000/ready
curl --fail --silent --show-error --max-time 15 http://127.0.0.1/ready
curl --fail --silent --show-error --max-time 15 --output /dev/null http://127.0.0.1/
printf '\nDeployment checks passed.\n'
