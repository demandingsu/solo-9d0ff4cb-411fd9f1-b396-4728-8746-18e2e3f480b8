"""Jinja 过滤器。"""
from __future__ import annotations

from markupsafe import Markup, escape


def nl2br(value) -> Markup:
    """把纯文本中的换行转成 <br>，同时对内容做 HTML 转义。"""
    if value is None:
        return Markup("")
    return Markup("<br>\n").join(escape(str(line)) for line in str(value).split("\n"))


def register_filters(app) -> None:
    app.jinja_env.filters["nl2br"] = nl2br
