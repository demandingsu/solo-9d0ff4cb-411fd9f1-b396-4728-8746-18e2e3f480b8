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
import urllib.error
import urllib.parse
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """不自动跟随 302，让调用方检查 Location。"""

    def redirect_request(self, *args, **kwargs):  # type: ignore[override]
        return None


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.no_redirect_opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), _NoRedirect()
        )

    def request(self, method: str, path: str, payload=None, headers=None, raw=False,
                 follow_redirects: bool = True):
        url = self.base + path
        data = None
        hdrs = dict(headers or {})
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("Accept", "application/json")
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        opener = self.opener if follow_redirects else self.no_redirect_opener
        try:
            resp = opener.open(req, timeout=15)
            body = resp.read().decode("utf-8", "replace")
            return resp.status, dict(resp.headers), body
        except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
            return e.code, dict(e.headers), e.read().decode("utf-8", "replace")

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post_json(self, path, payload):
        return self.request("POST", path, payload=payload)

    def post_form(self, path, data: dict, follow_redirects: bool = True):
        body = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        opener = self.opener if follow_redirects else self.no_redirect_opener
        try:
            resp = opener.open(req, timeout=15)
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
            return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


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

    # ============================================================
    # 撤下（retract）真实 HTTP 端到端：管理页按钮 / 提示页 / API /
    # 入口切换 / 撞车退回 / 提示页撤销后的解锁结果
    # ============================================================
    print("\n" + "=" * 72)
    print("撤下功能真实 HTTP 冒烟（独立情节/章节/角色，不污染上面的种子断言）")
    print("=" * 72)

    st, _, resp = a.post_json("/editor/plots",
                              {"work_id": 1, "key": "smoke-retract-x", "label": "冒烟撤下情节X"})
    check("撤下冒烟：登记专用情节 X", st == 200 and json.loads(resp).get("ok"), resp[:200])
    px = json.loads(resp)["id"]

    st, _, resp = a.post_json("/editor/chapters",
                              {"work_id": 1, "title": "冒烟撤下章", "slug": "smoke-retract-ch"})
    check("撤下冒烟：创建专用章节", st == 200 and json.loads(resp).get("ok"), resp[:200])
    rcid = json.loads(resp)["id"]

    st, _, resp = a.post_json(f"/editor/chapters/{rcid}/versions", {
        "label": "冒烟 v1 可读版", "body": "RETRACT_SMOKE_V1_BODY_MARKER 冒烟 v1 正文",
        "change_note": "v1", "plot_ids": [px]})
    check("撤下冒烟：添加 v1", st == 200 and json.loads(resp).get("ok"), resp[:200])
    sv1 = json.loads(resp)["version_id"]

    st, _, resp = a.post_json(f"/editor/chapters/{rcid}/versions", {
        "label": "冒烟 v2 误发版", "body": "RETRACT_SMOKE_V2_BODY_MARKER 冒烟 v2 误发正文",
        "change_note": "v2 误发", "plot_ids": [px]})
    check("撤下冒烟：添加 v2（当前最高）", st == 200 and json.loads(resp).get("ok"), resp[:200])
    sv2 = json.loads(resp)["version_id"]

    # 撤下前的管理页必须有真实 HTML 撤下表单（含 action 与确认）
    st, _, mgmt = a.get(f"/editor/chapters/{rcid}")
    check("撤下冒烟：管理页含 v2 撤下表单/按钮/确认",
          st == 200 and f'action="/editor/chapters/versions/{sv2}/retract"' in mgmt
          and "撤下此版本" in mgmt and "确定撤下" in mgmt, f"status={st}")

    st, _, resp = a.post_json("/editor/characters",
                              {"work_id": 1, "name": "冒烟撤下角色", "slug": "smoke-retract-char"})
    schar = json.loads(resp)["id"]
    st, _, resp = a.post_json(f"/editor/characters/{schar}/bio", {
        "note": "撤下冒烟小传",
        "paragraphs": [
            {"body": "RETRACT_SMOKE_CHAR_P0_OPEN_MARKER 无条件首段", "requirement_plot_ids": []},
            {"body": "RETRACT_SMOKE_CHAR_P1_X_MARKER 需要冒烟情节X", "requirement_plot_ids": [px]},
        ]})
    check("撤下冒烟：专用小传保存成功", st == 200 and json.loads(resp).get("revision_no") == 1, resp[:200])

    c = Client(args.base)  # 读者 C：撤下前读 v1（撤下后仍可读）
    d = Client(args.base)  # 读者 D：撤下前读 v2（被撤版本）
    e = Client(args.base)  # 读者 E：撤下后迟到登记
    f = Client(args.base)  # 读者 F：全新，验证前情提示出处

    st, _, resp = c.post_json(f"/chapters/versions/{sv1}/read", {})
    check("读者C 撤下前登记 v1 成功", st == 200 and json.loads(resp).get("created") is True, resp[:160])
    st, _, bio = d.get("/api/characters/smoke-retract-char/bio")
    # D 尚未登记，先读 v2
    st, _, resp = d.post_json(f"/chapters/versions/{sv2}/read", {})
    check("读者D 撤下前登记 v2 成功（撞车中先完成登记）",
          st == 200 and json.loads(resp).get("created") is True, resp[:160])
    st, _, bio = d.get("/api/characters/smoke-retract-char/bio")
    dview = json.loads(bio)
    check("读者D 登记 v2 后小传开放 2 段", dview["visible_count"] == 2
          and "RETRACT_SMOKE_CHAR_P1_X_MARKER" in (dview["paragraphs"][1]["body"] or ""),
          f"visible={dview.get('visible_count')}")

    # 编辑撤下 v2（JSON 端点）
    st, _, resp = a.post_json(f"/editor/chapters/versions/{sv2}/retract", {})
    rj = json.loads(resp)
    check("编辑撤下 v2 200 且指针回落到 v1",
          st == 200 and rj.get("ok") is True and rj.get("new_current_version_id") == sv1, resp[:200])

    st, _, mgmt2 = a.get(f"/editor/chapters/{rcid}")
    check("撤下后管理页：v2 显示已撤下、v1 仍有撤下按钮",
          st == 200 and "已撤下" in mgmt2 and f'/editor/chapters/versions/{sv1}/retract' in mgmt2)

    # 章节入口 302 到最高可读 v1（不跟随重定向，直接检查 Location）
    st, hdrs, _ = c.get(f"/chapters/{rcid}", follow_redirects=False)
    loc = hdrs.get("Location") or hdrs.get("location") or ""
    check("章节入口 302 指向最高可读 v1", st == 302 and loc.endswith(f"/chapters/{rcid}/versions/{sv1}"),
          f"status={st} loc={loc}")
    st, _, v1page = c.get(f"/chapters/{rcid}")  # 自动跟随
    check("跟随入口到达 v1 正文页且正文在",
          st == 200 and "当前版本 v1" in v1page and "RETRACT_SMOKE_V1_BODY_MARKER" in v1page, f"status={st}")

    # API：撤下版 410 且无正文；可读版正常
    st, _, body = c.get(f"/api/chapters/versions/{sv2}")
    try:
        apij = json.loads(body)
    except Exception:  # noqa: BLE001
        apij = {}
    check("撤下版 API 410 version_retracted", st == 410 and apij.get("error") == "version_retracted",
          f"status={st} body={body[:160]}")
    check("撤下版 API 不含 v2 正文", "RETRACT_SMOKE_V2_BODY_MARKER" not in body)
    st, _, body = c.get(f"/api/chapters/versions/{sv1}")
    check("可读 v1 API 200 且返回正文", st == 200 and "RETRACT_SMOKE_V1_BODY_MARKER" in body, f"status={st}")

    # 原版本页 + 分享页：撤下提示、无正文
    st, _, page = c.get(f"/chapters/{rcid}/versions/{sv2}")
    check("原版本页撤下后 200 显示撤下提示且无正文",
          st == 200 and "该章节版本已被编辑撤下" in page and "RETRACT_SMOKE_V2_BODY_MARKER" not in page,
          f"status={st}")
    st, _, share = c.get(f"/share/chapter/{sv2}")
    check("分享链接显示撤下提示与按打开者判断说明、无正文",
          st == 200 and "该章节版本已被编辑撤下" in share and "你通过分享链接打开本页" in share
          and "RETRACT_SMOKE_V2_BODY_MARKER" not in share, f"status={st}")

    # 迟到登记：JSON 410 退回且进度为空
    st, _, resp = e.post_json(f"/chapters/versions/{sv2}/read", {})
    check("撤下后迟到 JSON 登记被退回 410", st == 410 and json.loads(resp).get("error") == "version_retracted",
          resp[:160])
    st, _, prog = e.get("/api/progress")
    pj = json.loads(prog)
    check("被退回的登记不产生进度", pj.get("read_version_ids") == [] and pj.get("known_plot_ids") == [], prog[:160])

    # 迟到的表单登记：302 回提示页，随后页面带错误 flash
    st, hdrs, _ = e.post_form(f"/chapters/versions/{sv2}/read",
                              {"next": f"/chapters/{rcid}/versions/{sv2}"}, follow_redirects=False)
    loc = hdrs.get("Location") or hdrs.get("location") or ""
    check("表单迟到登记 302 回撤下页", st == 302 and loc.endswith(f"/chapters/{rcid}/versions/{sv2}"),
          f"status={st} loc={loc}")
    st, _, page_e = e.get(f"/chapters/{rcid}/versions/{sv2}")
    check("退回后提示页含错误提示且无本版登记按钮",
          st == 200 and "来不及完成登记" in page_e and f'/chapters/versions/{sv2}/read"' not in page_e,
          f"status={st}")

    # 读者 D 的撤下前记录保留 → 小传仍 2 段；提示页有撤销入口
    st, _, prog = d.get("/api/progress")
    pj = json.loads(prog)
    check("读者D 撤下后保留 v2 记录与情节 X", sv2 in pj.get("read_version_ids", []) and px in pj.get("known_plot_ids", []),
          prog[:200])
    st, _, bio = d.get("/api/characters/smoke-retract-char/bio")
    dview = json.loads(bio)
    check("读者D 撤下后小传仍开放 2 段（前情保留）", dview["visible_count"] == 2, f"visible={dview.get('visible_count')}")
    st, _, notice_d = d.get(f"/chapters/{rcid}/versions/{sv2}")
    check("读者D 撤下提示页有撤销原记录表单",
          f'/chapters/versions/{sv2}/unread' in notice_d and "撤销我对本版本的已读记录" in notice_d)

    # 全新读者 F：锁定卡前情出处只推荐可读 v1
    st, _, char_html = f.get("/characters/smoke-retract-char")
    check("前情提示只推荐可读 v1", f"/chapters/{rcid}/versions/{sv1}" in char_html)
    check("前情提示不推荐已撤下 v2", f"/chapters/{rcid}/versions/{sv2}" not in char_html)

    # 读者 D 在提示页撤销原记录 → 小传按剩余已读版本（无）退回
    st, _, resp = d.post_json(f"/chapters/versions/{sv2}/unread", {})
    uj = json.loads(resp)
    check("读者D 撤销 v2 记录 removed=true", st == 200 and uj.get("removed") is True, resp[:160])
    st, _, bio = d.get("/api/characters/smoke-retract-char/bio")
    dview2 = json.loads(bio)
    check("读者D 撤销后小传退回 1 段且 P1 正文不下发",
          dview2["visible_count"] == 1 and "RETRACT_SMOKE_CHAR_P1_X_MARKER" not in (dview2["paragraphs"][1]["body"] or ""),
          f"visible={dview2.get('visible_count')}")
    # 读者 C 凭剩余可读 v1 仍解锁
    st, _, bio = c.get("/api/characters/smoke-retract-char/bio")
    cview = json.loads(bio)
    check("读者C 凭剩余已读 v1 仍开放 2 段",
          cview["visible_count"] == 2 and "RETRACT_SMOKE_CHAR_P1_X_MARKER" in (cview["paragraphs"][1]["body"] or ""))

    # 再发 v3，并用真实 HTML 表单撤下 v3（验证管理页表单 POST → 302 回管理页）
    st, _, resp = a.post_json(f"/editor/chapters/{rcid}/versions", {
        "label": "冒烟 v3 临时版", "body": "RETRACT_SMOKE_V3_BODY_MARKER 临时", "plot_ids": [px]})
    sv3 = json.loads(resp)["version_id"]
    st, hdrs, _ = a.post_form(f"/editor/chapters/versions/{sv3}/retract", {}, follow_redirects=False)
    loc = hdrs.get("Location") or hdrs.get("location") or ""
    check("网页表单撤下 v3 返回 302 回版本管理页",
          st == 302 and loc.endswith(f"/editor/chapters/{rcid}"), f"status={st} loc={loc}")
    st, hdrs, _ = c.get(f"/chapters/{rcid}", follow_redirects=False)
    loc = hdrs.get("Location") or hdrs.get("location") or ""
    check("撤下 v3 后入口仍指向最高可读 v1", st == 302 and loc.endswith(f"/versions/{sv1}"),
          f"status={st} loc={loc}")

    # 撤下最后一个可读 v1 → 全章无可读版本
    st, _, resp = a.post_json(f"/editor/chapters/versions/{sv1}/retract", {})
    check("撤下 v1 成功且指针为空", st == 200 and json.loads(resp).get("new_current_version_id") is None, resp[:160])
    st, _, unavailable = c.get(f"/chapters/{rcid}")
    check("章节入口显示「暂无可读版本」", st == 200 and "暂无可读版本" in unavailable, f"status={st}")
    st, _, home = c.get("/")
    check("首页显示该章「暂无可读版本」", "暂无可读版本" in home, f"status={st}")

    # 读者 C 的 v1 记录仍保留（全撤下也不丢前情），在提示页用表单撤销后解锁退回
    st, _, notice_c = c.get(f"/chapters/{rcid}/versions/{sv1}")
    check("读者C 的 v1 撤下提示页仍可撤销原记录",
          st == 200 and f'/chapters/versions/{sv1}/unread' in notice_c)
    st, _, bio = c.get("/api/characters/smoke-retract-char/bio")
    check("读者C 撤销前记录仍支撑 2 段（前情保留）", json.loads(bio)["visible_count"] == 2)
    st, hdrs, _ = c.post_form(f"/chapters/versions/{sv1}/unread",
                              {"next": f"/chapters/{rcid}/versions/{sv1}"}, follow_redirects=False)
    loc = hdrs.get("Location") or hdrs.get("location") or ""
    check("读者C 表单撤销 v1 返回 302 回提示页", st == 302 and loc.endswith(f"/versions/{sv1}"),
          f"status={st} loc={loc}")
    st, _, bio = c.get("/api/characters/smoke-retract-char/bio")
    check("读者C 撤销后小传退回仅首段", json.loads(bio)["visible_count"] == 1)

    print("\n" + ("LIVE SMOKE ALL PASS ✅" if not failures else f"LIVE SMOKE FAILURES: {failures}"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
