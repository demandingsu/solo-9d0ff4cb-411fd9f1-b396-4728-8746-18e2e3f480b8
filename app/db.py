"""SQLite 连接与初始化。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(db_path: str) -> sqlite3.Connection:
    """打开一个带行工厂与稳妥 PRAGMA 的连接。"""
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL 让 gunicorn 多线程/多 worker 下的读写更少互相阻塞
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(db_path: str) -> None:
    """建表（幂等），并对旧版数据库做轻量列迁移。"""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        # 旧库（撤下功能上线前）的 chapter_versions 没有 retracted_at。
        # 必须先补列再执行 schema.sql——脚本里的复合索引会引用该列，
        # 否则在旧表上 CREATE INDEX 会报 no such column。
        existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(chapter_versions)")}
        if existing_cols and "retracted_at" not in existing_cols:
            conn.execute("ALTER TABLE chapter_versions ADD COLUMN retracted_at TEXT")
            conn.commit()

        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

        # 兜底：若上表步骤因任何原因未加列（例如更老的中间状态），这里再补一次
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(chapter_versions)")}
        if "retracted_at" not in columns:
            conn.execute("ALTER TABLE chapter_versions ADD COLUMN retracted_at TEXT")
        conn.commit()
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    """请求级连接，teardown 时关闭。"""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(exc: BaseException | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()
