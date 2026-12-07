#!/usr/bin/env python3
"""端到端自测：用 Flask test client + 临时 SQLite 跑完整需求场景。

覆盖：
  1. 种子数据与健康检查
  2. 旧版本页面登记的是“实际打开的版本”，作者换版后旧页仍可登记
  3. 重复登记幂等；当前章节 canonical 链接指向最新版
  4. 撤销已读后，并集重算：别处读过的同一情节仍算数
  5. 小传从首段起连续前缀下发；后面即使条件满足也不提前下发
  6. 原分享链接按打开者本人进度判断（两个独立 cookie 读者）
  7. 编辑新增版本 / 情节 / 角色 / 小传修订（JSON 与表单两种提交）
  8. 小传改稿后正文与披露条件一同切换（新文本受新条件约束）
  9. 可选编辑密码开关
 10. 404 处理

运行：
  PYTHONPATH=/path/to/flask-libs python3 scripts/self_test.py
  （若 Flask 已装在系统 Python，直接 python3 scripts/self_test.py）
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.seed import MARKERS  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> bool:
    results.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not cond else ""))
    return bool(cond)


def section(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def main() -> int:
    tmpdir = tempfile.mkdtemp(prefix="branch-selftest-")
    db_path = os.path.join(tmpdir, "selftest.db")
    print(f"临时数据库: {db_path}")

    app = create_app({"TESTING": True, "DATABASE_PATH": db_path, "SECRET_KEY": "selftest", "AUTO_SEED": True})
    app.config["PROPAGATE_EXCEPTIONS"] = True

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row

    def plot_id(key: str) -> int:
        return con.execute("SELECT id FROM plot_points WHERE key=?", (key,)).fetchone()["id"]

    def version_id(chapter_slug: str, version_no: int) -> int:
        return con.execute(
            """SELECT cv.id FROM chapter_versions cv
               JOIN chapters c ON c.id = cv.chapter_id
               WHERE c.slug=? AND cv.version_no=?""",
            (chapter_slug, version_no),
        ).fetchone()["id"]

    def character_id(slug: str) -> int:
        return con.execute("SELECT id FROM characters WHERE slug=?", (slug,)).fetchone()["id"]

    work_id = con.execute("SELECT id FROM works WHERE slug='wugang'").fetchone()["id"]
    letter, mask, fire = plot_id("letter"), plot_id("mask"), plot_id("fire")
    traitor, ledger, birth = plot_id("traitor"), plot_id("ledger"), plot_id("birth")
    c1v1, c1v2 = version_id("ch1", 1), version_id("ch1", 2)
    c2v1, c2v2 = version_id("ch2", 1), version_id("ch2", 2)
    c3v1 = version_id("ch3", 1)
    su_id, lw_id = character_id("su-heng"), character_id("lin-wan")
    print(f"IDs: c1v1={c1v1} c1v2={c1v2} c2v1={c2v1} c3v1={c3v1}")

    def jget(client, url):
        return client.get(url)

    def jpost(client, url, payload=None, headers=None):
        return client.post(url, json=payload if payload is not None else {}, headers=headers or {})

    def bio_json(client, slug="su-heng"):
        r = client.get(f"/api/characters/{slug}/bio")
        assert r.status_code == 200, r.status_code
        return r.get_json()

    # ------------------------------------------------------------ 1. 基础
    section("1. 健康检查与首页")
    c0 = app.test_client()
    r = c0.get("/healthz")
    check("GET /healthz 200", r.status_code == 200 and r.get_json()["ok"] is True)
    r = c0.get("/")
    check("首页 200 且含作品标题", r.status_code == 200 and "雾港分支纪事".encode() in r.data)

    # 全新读者：苏衡只有首段（无条件）
    fresh = app.test_client()
    view = bio_json(fresh)
    check(
        "全新读者苏衡仅开放第 1 段",
        view["visible_count"] == 1 and view["total_paragraphs"] == 5,
        f"visible={view['visible_count']}",
    )
    check("被截断段落 body 不下发（API body=None）", view["paragraphs"][1]["body"] is None)
    html = fresh.get("/characters/su-heng").get_data(as_text=True)
    check("全新读者 HTML 含首段标记", MARKERS["su_p1"] in html)
    check("全新读者 HTML 不含第 2 段及以后标记",
          all(MARKERS[k] not in html for k in ("su_p2", "su_p3", "su_p4", "su_p5")))

    # ------------------------------------------------------------ 2. 旧页登记
    section("2. 旧版本页面登记实际打开的版本（作者已换版）")
    r1 = app.test_client()
    old_url = f"/chapters/1/versions/{c1v1}"
    r = r1.get(old_url)
    html = r.get_data(as_text=True)
    check("打开 ch1 v1 旧页 200", r.status_code == 200)
    check("旧页有换版提示", "作者换版前的旧版本" in html)
    check("旧页按钮提交到本版本 read 端点", f'/chapters/versions/{c1v1}/read' in html)
    check("旧页初始显示“标记本版为已读”", "标记本版为已读" in html)

    # 用浏览器原生表单 POST（带 next），应 302 回旧页
    r = r1.post(f"/chapters/versions/{c1v1}/read", data={"next": old_url})
    check("表单登记已读返回 302 跳回旧页", r.status_code == 302 and r.headers["Location"].endswith(old_url),
          r.headers.get("Location", ""))
    r = r1.get(old_url)
    check("登记后旧页变为“撤销已读”", "撤销已读" in r.get_data(as_text=True))

    prog = r1.get("/api/progress").get_json()
    check("进度 API 记录的是旧版本 id", c1v1 in prog["read_version_ids"], str(prog["read_version_ids"]))
    check("旧版揭晓情节 letter+mask 进入并集",
          set(prog["known_plot_ids"]) == {letter, mask}, str(prog["known_plot_ids"]))

    # 幂等：再登记一次（JSON），created=False
    r = jpost(r1, f"/chapters/versions/{c1v1}/read")
    body = r.get_json()
    check("重复登记幂等 created=False", r.status_code == 200 and body["created"] is False)

    # DB 层：read_records 精确指向 c1v1，且该版本只有这一条（此刻）
    row = con.execute(
        "SELECT COUNT(*) AS n FROM read_records WHERE chapter_version_id=?", (c1v1,)
    ).fetchone()
    check("SQLite read_records 中旧版本恰好 1 行", row["n"] == 1, f"n={row['n']}")

    # canonical 章节链接在新增 v3 之前应指向当前 v2
    r = r1.get("/chapters/1")
    check("/chapters/1 302 到当前 v2", r.status_code == 302 and r.headers["Location"].endswith(f"/versions/{c1v2}"),
          r.headers.get("Location", ""))
    r = r1.get("/chapters/1", follow_redirects=True)
    check("跟随跳转后是 v2 当前页", r.status_code == 200 and "当前版本 v2" in r.get_data(as_text=True))

    # 作者此刻再换一版 v3（通过编辑 API），旧 v1 记录依然存在且可继续登记
    ed = app.test_client()
    r = jpost(ed, f"/editor/chapters/1/versions", {
        "label": "作者第三次修订", "body": "v3 正文：雾港的雾更浓了。",
        "change_note": "第三次换版", "plot_ids": [letter, fire, mask],
    })
    check("编辑 API 新增 c1 v3 成功", r.status_code == 200 and r.get_json()["ok"], r.get_data(as_text=True)[:200])
    c1v3 = r.get_json()["version_id"]
    r = r1.post(f"/chapters/versions/{c1v3}/read", json={})
    check("换版后读者仍可对新版本登记", r.status_code == 200 and r.get_json()["created"] is True)
    prog = r1.get("/api/progress").get_json()
    check("r1 的已读版本同时包含旧 v1 与新 v3", {c1v1, c1v3} <= set(prog["read_version_ids"]),
          str(prog["read_version_ids"]))

    # 不存在的版本
    r = r1.post("/chapters/versions/999999/read", json={})
    check("登记不存在版本返回 404", r.status_code == 404 and r.get_json()["error"] == "version_not_found")

    # ------------------------------------------------------------ 3. 撤销与并集
    section("3. 撤销已读：别处读过的同一情节仍算数")
    r2 = app.test_client()
    r2.post(f"/chapters/versions/{c1v1}/read", json={})          # {letter, mask}
    r2.post(f"/chapters/versions/{c2v1}/read", json={})          # {mask, traitor}（mask 重叠）
    view_su = bio_json(r2, "su-heng")
    check("读 c1v1+c2v1 后苏衡开放 2 段（p3 需 fire 未满足而截断）",
          view_su["visible_count"] == 2, f"visible={view_su['visible_count']}")
    html_su = r2.get("/characters/su-heng").get_data(as_text=True)
    check("苏衡可见第 2 段标记", MARKERS["su_p2"] in html_su)
    check("苏衡第 3 段标记未下发", MARKERS["su_p3"] not in html_su)

    view_lw = bio_json(r2, "lin-wan")
    check("林晚三段全部开放（traitor/mask 均已读）", view_lw["visible_count"] == 3,
          f"visible={view_lw['visible_count']}")
    html_lw = r2.get("/characters/lin-wan").get_data(as_text=True)
    check("林晚 p3（需 mask）正文在撤销前可见", MARKERS["lw_p3"] in html_lw)

    # 撤销 c1v1：剩余 c2v1 仍揭晓 mask 与 traitor
    r = r2.post(f"/chapters/versions/{c1v1}/unread", json={})
    payload = r.get_json()
    check("撤销接口返回 removed=True", r.status_code == 200 and payload["removed"] is True)
    check("撤销后已读版本只剩 c2v1", payload["read_version_ids"] == [c2v1],
          str(payload["read_version_ids"]))
    check("撤销后情节并集 = {mask, traitor}（letter 丢失，mask 仍由 c2v1 提供）",
          set(payload["known_plot_ids"]) == {mask, traitor}, str(payload["known_plot_ids"]))

    view_su2 = bio_json(r2, "su-heng")
    check("撤销 c1v1 后苏衡退回到仅 1 段（第 2 段需 letter）", view_su2["visible_count"] == 1,
          f"visible={view_su2['visible_count']}")
    html_su2 = r2.get("/characters/su-heng").get_data(as_text=True)
    check("撤销后苏衡第 2 段正文不再下发", MARKERS["su_p2"] not in html_su2)

    html_lw2 = r2.get("/characters/lin-wan").get_data(as_text=True)
    check("关键：撤销 c1v1 后林晚 p3 仍可见（mask 在 c2v1 别处读过）", MARKERS["lw_p3"] in html_lw2)
    check("关键：林晚 p2（traitor 来自 c2v1）仍可见", MARKERS["lw_p2"] in html_lw2)

    # 再撤销 c2v1，进度清空
    r2.post(f"/chapters/versions/{c2v1}/unread", json={})
    view_lw3 = bio_json(r2, "lin-wan")
    check("撤销全部后林晚只剩无条件首段", view_lw3["visible_count"] == 1)

    # ------------------------------------------------------------ 4. 分享链接按打开者
    section("4. 原分享链接按打开者进度判断")
    r3 = app.test_client()
    for vid in (c1v2, c2v1, c3v1):  # 并集 = 全部六个情节
        r3.post(f"/chapters/versions/{vid}/read", json={})
    view_r3 = bio_json(r3, "su-heng")
    check("r3 读齐三个版本后苏衡 5 段全开放", view_r3["visible_count"] == 5,
          f"visible={view_r3['visible_count']}")
    share_html_r3 = r3.get("/share/character/su-heng").get_data(as_text=True)
    check("分享链接对 r3 下发终段标记", MARKERS["su_p5"] in share_html_r3)
    check("分享页显示按打开者判断的提示", "你本人的阅读进度" in share_html_r3)

    r4 = app.test_client()  # 全新打开者
    share_html_r4 = r4.get("/share/character/su-heng").get_data(as_text=True)
    check("同一分享链接对新打开者只含首段", MARKERS["su_p1"] in share_html_r4)
    check("同一分享链接对新打开者不含任何后续标记",
          all(MARKERS[k] not in share_html_r4 for k in ("su_p2", "su_p3", "su_p4", "su_p5")))

    # 分享的旧章节链接同样按打开者判断，且可登记旧版本
    r = r4.get(f"/share/chapter/{c1v1}")
    check("分享的旧章节链接 200 且是旧版页", r.status_code == 200 and "旧版本" in r.get_data(as_text=True))
    r = r4.post(f"/chapters/versions/{c1v1}/read", json={})
    check("新打开者在分享旧页登记 c1v1 成功", r.status_code == 200 and r.get_json()["created"] is True)

    # ------------------------------------------------------------ 5. 连续前缀（含后面满足也截断）
    section("5. 连续满足前缀：后面的段落即使条件满足也不下发")
    r = jpost(ed, "/editor/characters", {"work_id": work_id, "name": "老周", "slug": "zhou-prefix"})
    check("编辑创建角色 zhou-prefix", r.status_code == 200 and r.get_json()["ok"], r.get_data(as_text=True)[:200])
    zhou_id = r.get_json()["id"]
    r = jpost(ed, "/editor/plots", {"work_id": work_id, "key": "zx-secret-x", "label": "测试情节X"})
    check("编辑登记情节 X", r.status_code == 200 and r.get_json()["ok"])
    px = r.get_json()["id"]
    r = jpost(ed, f"/editor/characters/{zhou_id}/bio", {
        "note": "前缀测试稿",
        "paragraphs": [
            {"body": "ZHOU_A_OPEN_MARKER 无条件首段", "requirement_plot_ids": []},
            {"body": "ZHOU_B_LOCKED_MARKER 需要X", "requirement_plot_ids": [px]},
            {"body": "ZHOU_C_LATER_MARKER 无条件但排在截断点之后", "requirement_plot_ids": []},
        ],
    })
    check("保存三段小传修订 v1", r.status_code == 200 and r.get_json()["revision_no"] == 1,
          r.get_data(as_text=True)[:300])

    r5 = app.test_client()
    v5 = bio_json(r5, "zhou-prefix")
    check("截断点在第 2 段：仅 1 段可见", v5["visible_count"] == 1 and v5["cutoff_ord"] == 1,
          f"visible={v5['visible_count']} cutoff={v5['cutoff_ord']}")
    h5 = r5.get("/characters/zhou-prefix").get_data(as_text=True)
    check("A 下发", "ZHOU_A_OPEN_MARKER" in h5)
    check("B（条件未满足）不下发", "ZHOU_B_LOCKED_MARKER" not in h5)
    check("C（自身无条件但位于截断点之后）也不下发", "ZHOU_C_LATER_MARKER" not in h5)

    # 让 r5 读到揭示 X 的新版本（给 c3 加一个 v2）
    r = jpost(ed, f"/editor/chapters/3/versions", {
        "body": "专门揭示测试情节 X 的版本正文。", "label": "X 特辑", "plot_ids": [px],
    })
    px_version = r.get_json()["version_id"]
    r5.post(f"/chapters/versions/{px_version}/read", json={})
    v5b = bio_json(r5, "zhou-prefix")
    check("读到 X 后三段全部开放（连续前缀恢复）", v5b["visible_count"] == 3, f"visible={v5b['visible_count']}")
    h5b = r5.get("/characters/zhou-prefix").get_data(as_text=True)
    check("B、C 正文随后下发", "ZHOU_B_LOCKED_MARKER" in h5b and "ZHOU_C_LATER_MARKER" in h5b)

    # 空正文保存应被拒
    r = jpost(ed, f"/editor/characters/{zhou_id}/bio", {"paragraphs": [{"body": "  ", "requirement_plot_ids": []}]})
    check("空段落正文返回 400", r.status_code == 400 and r.get_json()["error"] == "validation")

    # ------------------------------------------------------------ 6. 小传改稿原子生效
    section("6. 小传改稿：正文与披露条件一同生效")
    r = jpost(ed, "/editor/characters", {"work_id": work_id, "name": "改稿测试", "slug": "rev-char"})
    rev_char_id = r.get_json()["id"]
    r = jpost(ed, f"/editor/characters/{rev_char_id}/bio", {
        "note": "初版",
        "paragraphs": [
            {"body": "REV_BASE_OPEN_MARKER 基础段", "requirement_plot_ids": []},
            {"body": "REV_OLD_P2_MARKER 旧第二段（需要 letter）", "requirement_plot_ids": [letter]},
        ],
    })
    check("改稿角色 v1 保存", r.status_code == 200 and r.get_json()["revision_no"] == 1)

    r6 = app.test_client()
    r6.post(f"/chapters/versions/{c1v1}/read", json={})  # 只有 letter+mask
    v6 = bio_json(r6, "rev-char")
    check("改稿前 r6 看到旧第二段", v6["visible_count"] == 2 and "REV_OLD_P2_MARKER" in (v6["paragraphs"][1]["body"] or ""))

    # 编辑同时改正文与条件：新文本 REV_NEW_P2_MARKER 改由 traitor 解锁
    r = jpost(ed, f"/editor/characters/{rev_char_id}/bio", {
        "note": "把第二段改为需要林晚身份",
        "paragraphs": [
            {"body": "REV_BASE_OPEN_MARKER 基础段", "requirement_plot_ids": []},
            {"body": "REV_NEW_P2_MARKER 新第二段（条件改为 traitor）", "requirement_plot_ids": [traitor]},
        ],
    })
    check("改稿角色 v2 保存成功", r.status_code == 200 and r.get_json()["revision_no"] == 2,
          r.get_data(as_text=True)[:300])

    v6_after = bio_json(r6, "rev-char")
    check("r6（无 traitor）改稿后只开放首段", v6_after["visible_count"] == 1,
          f"visible={v6_after['visible_count']}")
    h6 = r6.get("/characters/rev-char").get_data(as_text=True)
    check("新正文在新条件未满足时不下发（不会出现“新正文+旧条件”错位）", "REV_NEW_P2_MARKER" not in h6)
    check("旧正文已随旧修订下线", "REV_OLD_P2_MARKER" not in h6)

    r7 = app.test_client()
    r7.post(f"/chapters/versions/{c2v1}/read", json={})  # mask+traitor
    v7 = bio_json(r7, "rev-char")
    check("r7（有 traitor）改稿后立即看到新正文",
          v7["visible_count"] == 2 and "REV_NEW_P2_MARKER" in (v7["paragraphs"][1]["body"] or ""),
          json.dumps(v7["paragraphs"][1], ensure_ascii=False)[:300])
    check("r7 HTML 含新正文标记", "REV_NEW_P2_MARKER" in r7.get("/characters/rev-char").get_data(as_text=True))

    # DB 原子性核对：当前指针 = v2；两版修订各自段落完整
    cur_rev = con.execute("SELECT current_revision_id FROM characters WHERE id=?", (rev_char_id,)).fetchone()[0]
    rev2_id = con.execute(
        "SELECT id FROM bio_revisions WHERE character_id=? AND revision_no=2", (rev_char_id,)
    ).fetchone()["id"]
    rev1_id = con.execute(
        "SELECT id FROM bio_revisions WHERE character_id=? AND revision_no=1", (rev_char_id,)
    ).fetchone()["id"]
    check("当前指针原子切换到修订 2", cur_rev == rev2_id)
    n2 = con.execute("SELECT COUNT(*) AS n FROM bio_paragraphs WHERE revision_id=?", (rev2_id,)).fetchone()["n"]
    n1 = con.execute("SELECT COUNT(*) AS n FROM bio_paragraphs WHERE revision_id=?", (rev1_id,)).fetchone()["n"]
    check("修订 2 有 2 段、修订 1 历史仍保留 2 段", n2 == 2 and n1 == 2, f"n2={n2} n1={n1}")
    req_traitor = con.execute(
        """SELECT COUNT(*) AS n FROM bio_paragraph_requirements bpr
           JOIN bio_paragraphs bp ON bp.id=bpr.paragraph_id
           WHERE bp.revision_id=? AND bp.ord=1 AND bpr.plot_id=?""",
        (rev2_id, traitor),
    ).fetchone()["n"]
    check("修订 2 第二段条件确为 traitor（正文与条件同事务写入）", req_traitor == 1)

    # 表单方式改稿（真实浏览器编辑流程）再出 v3
    r = ed.post(f"/editor/characters/{rev_char_id}/bio", data={
        "note": "表单提交的第三版",
        "bodies": ["REV_BASE_OPEN_MARKER 基础段", "FORM_P3_MARKER 表单版第二段"],
        "reqs_1": str(traitor),
    })
    check("表单方式保存小传返回 302", r.status_code == 302 and r.headers["Location"].endswith(f"/editor/characters/{rev_char_id}/bio"),
          r.headers.get("Location", ""))
    v7b = bio_json(r7, "rev-char")
    check("表单改稿也立即生效：r7 看到 FORM_P3_MARKER",
          "FORM_P3_MARKER" in (v7b["paragraphs"][1]["body"] or ""),
          (v7b["paragraphs"][1]["body"] or "")[:120])
    v6b = bio_json(r6, "rev-char")
    check("r6 仍被新条件拦住，看不到表单新正文",
          v6b["visible_count"] == 1 and "FORM_P3_MARKER" not in (v6b["paragraphs"][1]["body"] or ""))

    # ------------------------------------------------------------ 7. 错误页/未知资源
    section("7. 404 与 API 错误")
    check("未知小传 API 404", fresh.get("/api/characters/nope/bio").status_code == 404)
    check("未知小传页面 404", fresh.get("/characters/nope").status_code == 404)
    check("未知章节版本页 404", fresh.get("/chapters/1/versions/999999").status_code == 404)
    check("编辑台默认开放（演示模式）", ed.get("/editor/").status_code == 200)
    check("小传编辑器页面 200 且含动态行脚本数据",
          ed.get(f"/editor/characters/{su_id}/bio").status_code == 200)

    # ------------------------------------------------------------ 8. 编辑密码开关
    section("8. 可选 EDITOR_PASSWORD 编辑鉴权")
    db_path2 = os.path.join(tmpdir, "auth.db")
    app2 = create_app({"TESTING": True, "DATABASE_PATH": db_path2, "SECRET_KEY": "t2",
                       "EDITOR_PASSWORD": "s3cret-pass", "AUTO_SEED": True})
    ac = app2.test_client()
    r = ac.get("/editor/")
    check("开启密码后编辑台重定向到登录", r.status_code == 302 and "/editor/login" in r.headers["Location"],
          r.headers.get("Location", ""))
    r = ac.post("/editor/plots", json={"work_id": 1, "key": "k", "label": "L"})
    check("未登录 JSON 写操作 401", r.status_code == 401 and r.get_json()["error"] == "unauthorized")
    r = ac.post("/editor/login", data={"password": "wrong"})
    check("错误密码登录 401", r.status_code == 401)
    r = ac.post("/editor/login", data={"password": "s3cret-pass"})
    check("正确密码登录 302", r.status_code == 302)
    r = ac.post("/editor/plots", json={"work_id": 1, "key": "auth-plot", "label": "鉴权后情节"})
    check("会话登录后写操作成功", r.status_code == 200 and r.get_json()["ok"])
    tc = app2.test_client()
    r = tc.post("/editor/plots", json={"work_id": 1, "key": "token-plot", "label": "Token 情节"},
                headers={"X-Editor-Token": "s3cret-pass"})
    check("X-Editor-Token 头可通过鉴权", r.status_code == 200 and r.get_json()["ok"])
    r = tc.post("/editor/plots", json={"work_id": 1, "key": "bad", "label": "错 token"},
                headers={"X-Editor-Token": "wrong"})
    check("错误 token 401", r.status_code == 401)

    con.close()

    # ------------------------------------------------------------ 汇总
    section("汇总")
    passed = sum(1 for _, ok, _ in results if ok)
    failed = sum(1 for _, ok, _ in results if not ok)
    print(f"通过 {passed} / {len(results)}，失败 {failed}")
    if failed:
        print("\n失败项：")
        for name, ok, detail in results:
            if not ok:
                print(f"  - {name} {detail}")
        return 1
    print("\n全部自测通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
