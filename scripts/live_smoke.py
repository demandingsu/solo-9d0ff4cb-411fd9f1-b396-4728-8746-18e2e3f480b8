#!/usr/bin/env python3
"""真实 HTTP 冒烟：对一个正在运行的服务器（如 gunicorn）走 cookie 罐 + HTTP。

用法：
  python3 scripts/live_smoke.py --base http://127.0.0.1:8011 --db /tmp/.../live.db
仅用标准库；--db 用于读取种子 ID（也可不传，脚本会从页面链接推断）。
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import re
import sqlite3
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.seed import MARKERS  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" -- {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method: str, path: str, payload=None, headers=None, raw=False):
        url = self.base + path
        data = None
        hdrs = dict(headers or {})
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("Accept", "application/json")
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            resp = self.opener.open(req, timeout=15)
            body = resp.read().decode("utf-8", "replace")
            return resp.status, dict(resp.headers), body
        except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
            return e.code, dict(e.headers), e.read().decode("utf-8", "replace")

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post_json(self, path, payload):
        return self.request("POST", path, payload=payload)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--db", default="")
    args = ap.parse_args()

    # 取种子 ID
    ids = {}
    if args.db and Path(args.db).exists():
        con = sqlite3.connect(args.db)
        con.row_factory = sqlite3.Row
        ids["c1v1"] = con.execute(
            "SELECT cv.id FROM chapter_versions cv JOIN chapters c ON c.id=cv.chapter_id "
            "WHERE c.slug='ch1' AND cv.version_no=1").fetchone()["id"]
        ids["c2v1"] = con.execute(
            "SELECT cv.id FROM chapter_versions cv JOIN chapters c ON c.id=cv.chapter_id "
            "WHERE c.slug='ch2' AND cv.version_no=1").fetchone()["id"]
        ids["letter"] = con.execute("SELECT id FROM plot_points WHERE key='letter'").fetchone()["id"]
        ids["mask"] = con.execute("SELECT id FROM plot_points WHERE key='mask'").fetchone()["id"]
        con.close()
    else:
        ids.update(c1v1=1, c2v1=3, letter=1, mask=2)

    a = Client(args.base)
    b = Client(args.base)

    st, _, body = a.get("/healthz")
    check("GET /healthz 200 JSON ok", st == 200 and json.loads(body)["ok"] is True, f"status={st}")

    st, _, css = a.get("/static/style.css")
    check("静态 CSS 200", st == 200 and "bio-paragraph" in css, f"status={st}")
    st, _, js = a.get("/static/app.js")
    check("静态 JS 200", st == 200 and "BIO_PLOTS" in js or st == 200)

    st, _, home = a.get("/")
    check("首页 200 且列出苏衡小传", st == 200 and "苏衡" in home and "人物小传" in home, f"status={st}")

    # 编辑台页面在 gunicorn 下可渲染
    st, _, edash = a.get("/editor/")
    check("编辑台 200（默认无密码）", st == 200 and "编辑台" in edash, f"status={st}")
    st, _, ech = a.get(f"/editor/chapters/1")
    check("章节版本编辑页 200", st == 200 and "添加新版本" in ech, f"status={st}")
    st, _, bioed = a.get("/editor/characters/1/bio")
    check("小传编辑页 200 且带 BIO_PLOTS 数据", st == 200 and "BIO_PLOTS" in bioed and "SU_P1_OPEN_MARKER" in bioed,
          f"status={st}")

    # 读者 A：全新 → 只看首段
    st, _, bio = a.get("/api/characters/su-heng/bio")
    view = json.loads(bio)
    check("读者A 初始 visible=1", st == 200 and view["visible_count"] == 1, f"visible={view.get('visible_count')}")

    # 旧版本页 HTML
    st, _, page = a.get(f"/chapters/1/versions/{ids['c1v1']}")
    check("旧版本页 200 含换版提示与已读按钮",
          st == 200 and "作者换版前的旧版本" in page and f"/chapters/versions/{ids['c1v1']}/read" in page,
          f"status={st}")

    # 真实 JSON 登记旧版本
    st, _, resp = a.post_json(f"/chapters/versions/{ids['c1v1']}/read", {})
    data = json.loads(resp)
    check("POST read 旧版本 200 created=true", st == 200 and data["created"] is True, resp[:200])
    check("进度并集含 letter/mask", set(data["known_plot_ids"]) >= {ids["letter"], ids["mask"]},
          str(data.get("known_plot_ids")))

    st, _, bio = a.get("/api/characters/su-heng/bio")
    view = json.loads(bio)
    check("登记旧版后苏衡开放 2 段", view["visible_count"] == 2, f"visible={view['visible_count']}")
    st, _, html = a.get("/characters/su-heng")
    check("HTML 下发 p2 标记、不下发 p3", MARKERS["su_p2"] in html and MARKERS["su_p3"] not in html)

    # 撤销旧版前先读 c2v1（mask 重叠），再撤销 c1v1
    a.post_json(f"/chapters/versions/{ids['c2v1']}/read", {})
    st, _, resp = a.post_json(f"/chapters/versions/{ids['c1v1']}/unread", {})
    data = json.loads(resp)
    check("撤销 c1v1 后 mask 仍由 c2v1 算数", ids["mask"] in data["known_plot_ids"]
          and ids["letter"] not in data["known_plot_ids"], str(data.get("known_plot_ids")))
    st, _, html = a.get("/characters/lin-wan")
    check("林晚 mask 段在撤销后仍下发", MARKERS["lw_p3"] in html)

    # 读者 B：同一分享链接，独立 cookie，进度为零
    st, _, share = b.get("/share/character/su-heng")
    check("读者B 分享页 200 且只见首段", st == 200 and MARKERS["su_p1"] in share
          and MARKERS["su_p2"] not in share and MARKERS["su_p5"] not in share, f"status={st}")
    st, _, share_ch = b.get(f"/share/chapter/{ids['c1v1']}")
    check("读者B 分享旧章节页 200", st == 200 and "旧版本" in share_ch, f"status={st}")

    # cookie 确实被种入两个罐
    check("读者A/B 持有独立 branch_rid cookie",
          any(c.name == "branch_rid" for c in a.jar) and any(c.name == "branch_rid" for c in b.jar)
          and {c.value for c in a.jar if c.name == "branch_rid"} != {c.value for c in b.jar if c.name == "branch_rid"})

    print("\n" + ("LIVE SMOKE ALL PASS ✅" if not failures else f"LIVE SMOKE FAILURES: {failures}"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
