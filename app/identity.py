"""读者身份：基于持久 cookie 的匿名读者标识。

分享链接本身不携带任何进度；谁打开，就用谁的 cookie 推导进度。
"""
from __future__ import annotations

import uuid

from flask import g, request

from .db import get_db

RID_COOKIE = "branch_rid"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 一年


def resolve_reader():
    """按 cookie 找到读者；没有则新建，并在响应时种 cookie。"""
    db = get_db()
    token = request.cookies.get(RID_COOKIE)
    reader = None
    if token:
        reader = db.execute(
            "SELECT * FROM readers WHERE cookie_id = ?", (token,)
        ).fetchone()

    new_token = None
    if reader is None:
        new_token = uuid.uuid4().hex
        cur = db.execute(
            "INSERT INTO readers (cookie_id) VALUES (?)", (new_token,)
        )
        db.commit()
        reader = db.execute(
            "SELECT * FROM readers WHERE id = ?", (cur.lastrowid,)
        ).fetchone()

    g.reader = reader
    g.reader_token = reader["cookie_id"]
    g.reader_needs_cookie = new_token is not None
    return reader


def set_reader_cookie(response):
    if getattr(g, "reader_needs_cookie", False):
        response.set_cookie(
            RID_COOKIE,
            g.reader_token,
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="Lax",
            path="/",
        )
    return response
