#!/bin/sh
# 容器启动入口：先确保 SQLite 表结构与演示数据就绪，再启动 WSGI 服务。
set -eu

echo "[entrypoint] database path: ${DATABASE_PATH:-/data/serial.db}"
python3 -m app.seed

exec "$@"
