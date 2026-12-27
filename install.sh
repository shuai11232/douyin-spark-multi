#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
umask 077
python3 -c 'import sys; assert sys.version_info >= (3, 10), "需要 Python 3.10 或更高版本"'
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
if [[ "${1:-}" != "--skip-deps" ]]; then
    .venv/bin/python -m playwright install-deps chromium
fi
.venv/bin/python -m playwright install --only-shell chromium
.venv/bin/python -m unittest -v test_spark
echo '安装完成。运行 .venv/bin/python spark.py login'
