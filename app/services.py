"""领域逻辑：阅读进度推导、小传连续披露、编辑写入。

关键语义
--------
1. 已读记录精确到「读者 × 章节版本」。
2. 读者真正掌握的情节 = 其所有已读版本所揭晓情节的并集。
   因此撤销某个版本的已读后，若同一情节还被别处读过的版本揭晓，它仍然算数。
3. 小传从首段起逐段检查所需前情；找到第一个不满足的段落即截断，
   只把连续满足条件的前缀下发给客户端（服务端就不返回后续正文）。
4. 编辑保存小传时，正文与逐段条件在同一个事务里写入新修订并切换指针，
   保证「正文和披露条件一同生效」。
"""
from __future__ import annotations

import sqlite3
from typing import Any, Iterable


class NotFound(LookupError):
    """请求的实体不存在。"""


class ValidationError(ValueError):
    """编辑提交的数据不合法。"""


class VersionRetracted(Exception):
    """章节版本已被编辑撤下：正文不再下发，也不能再登记已读。"""


# ---------------------------------------------------------------- 进度推导

def read_version_ids(db: sqlite3.Connection, reader_id: int) -> set[int]:
    rows = db.execute(
        "SELECT chapter_version_id FROM read_records WHERE reader_id = ?",
        (reader_id,),
    ).fetchall()
    return {row["chapter_version_id"] for row in rows}


def known_plot_ids(db: sqlite3.Connection, reader_id: int) -> set[int]:
    """该读者通过所有已读版本实际掌握的情节 id 并集。

    撤下版本不会删除其 read_records：读者撤下前已经读到的前情继续算数，
    只有读者本人在撤下提示页撤销那条记录后，并集才会重算。
    """
    rows = db.execute(
        """
        SELECT DISTINCT cvp.plot_id AS pid
        FROM read_records rr
        JOIN chapter_version_plots cvp
             ON cvp.chapter_version_id = rr.chapter_version_id
        WHERE rr.reader_id = ?
        """,
        (reader_id,),
    ).fetchall()
    return {row["pid"] for row in rows}


def mark_read(db: sqlite3.Connection, reader_id: int, version_id: int) -> bool:
    """登记「实际打开的章节版本」已读。幂等；返回是否为新登记。

    撤下撞车语义（与 ``retract_version`` 靠 SQLite 写锁串行化）：
    登记用一条 ``INSERT ... SELECT ... WHERE 版本仍可读`` 的条件语句完成，
    判断与写入在同一条语句内原子生效——
      * 若撤下事务先提交，条件不成立，插入 0 行并抛 ``VersionRetracted``，
        来不及登记的请求被退回、不留已读记录；
      * 若本条登记先拿到写锁并提交，撤下的 UPDATE 只能等登记完成后生效，
        这条记录属于「撤下生效前完成登记」，照常算作已读。
    """
    version = db.execute(
        "SELECT id, retracted_at FROM chapter_versions WHERE id = ?", (version_id,)
    ).fetchone()
    if version is None:
        raise NotFound(f"chapter version {version_id} not found")

    cur = db.execute(
        """
        INSERT OR IGNORE INTO read_records (reader_id, chapter_version_id)
        SELECT ?, ?
        WHERE EXISTS (
            SELECT 1 FROM chapter_versions
            WHERE id = ? AND retracted_at IS NULL
        )
        """,
        (reader_id, version_id, version_id),
    )
    db.commit()
    if cur.rowcount > 0:
        return True

    # rowcount == 0 有两种可能：唯一约束冲突（重复登记，幂等）或版本在
    # 条件语句执行的瞬间已被撤下。重新读取状态以区分。
    state = db.execute(
        "SELECT retracted_at FROM chapter_versions WHERE id = ?", (version_id,)
    ).fetchone()
    if state is not None and state["retracted_at"] is not None:
        raise VersionRetracted(f"chapter version {version_id} has been retracted")
    return False


def unmark_read(db: sqlite3.Connection, reader_id: int, version_id: int) -> bool:
    """撤销某版本的已读记录；情节是否仍算数由并集重新推导。"""
    cur = db.execute(
        "DELETE FROM read_records WHERE reader_id = ? AND chapter_version_id = ?",
        (reader_id, version_id),
    )
    db.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------- 查询

def get_work(db: sqlite3.Connection, work_id: int):
    return db.execute("SELECT * FROM works WHERE id = ?", (work_id,)).fetchone()


def get_character_by_slug(db: sqlite3.Connection, slug: str):
    return db.execute(
        """
        SELECT c.*, w.title AS work_title, w.slug AS work_slug
        FROM characters c
        JOIN works w ON w.id = c.work_id
        WHERE c.slug = ?
        ORDER BY c.id
        LIMIT 1
        """,
        (slug,),
    ).fetchone()


def get_chapter_version(db: sqlite3.Connection, chapter_id: int, version_id: int):
    return db.execute(
        """
        SELECT cv.*, c.title AS chapter_title, c.slug AS chapter_slug,
               c.work_id AS work_id, c.current_version_id AS current_version_id
        FROM chapter_versions cv
        JOIN chapters c ON c.id = cv.chapter_id
        WHERE cv.id = ? AND cv.chapter_id = ?
        """,
        (version_id, chapter_id),
    ).fetchone()


def latest_readable_version(db: sqlite3.Connection, chapter_id: int):
    """该章版本号最高、且未撤下（正文仍可打开）的版本；一版都没有返回 None。

    首页章节卡片与 ``/chapters/<cid>`` 章节入口都以它为准，而不是盲信
    ``chapters.current_version_id`` 指针（撤下当前版时指针也会被同步重算）。
    """
    return db.execute(
        """
        SELECT * FROM chapter_versions
        WHERE chapter_id = ? AND retracted_at IS NULL
        ORDER BY version_no DESC, id DESC
        LIMIT 1
        """,
        (chapter_id,),
    ).fetchone()


def version_plots(db: sqlite3.Connection, version_id: int):
    return db.execute(
        """
        SELECT pp.id, pp.key, pp.label, pp.description
        FROM plot_points pp
        JOIN chapter_version_plots cvp ON cvp.plot_id = pp.id
        WHERE cvp.chapter_version_id = ?
        ORDER BY pp.id
        """,
        (version_id,),
    ).fetchall()


def plot_sources(db: sqlite3.Connection, plot_ids: Iterable[int]) -> list[dict[str, Any]]:
    """返回若干情节分别由哪些章节版本揭晓（用于解锁提示，只给章节/版本出处）。"""
    ids = [int(i) for i in plot_ids]
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = db.execute(
        f"""
        SELECT DISTINCT pp.id AS plot_id, pp.label AS plot_label,
               c.id AS chapter_id, c.title AS chapter_title, c.ord AS chapter_ord,
               cv.id AS version_id, cv.version_no AS version_no, cv.label AS version_label
        FROM plot_points pp
        JOIN chapter_version_plots cvp ON cvp.plot_id = pp.id
        JOIN chapter_versions cv ON cv.id = cvp.chapter_version_id
        JOIN chapters c ON c.id = cv.chapter_id
        WHERE pp.id IN ({placeholders})
          AND cv.retracted_at IS NULL
        ORDER BY c.ord, cv.version_no, pp.id
        """,
        ids,
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- 小传披露

def _paragraph_requirements(db: sqlite3.Connection, paragraph_id: int) -> list[dict]:
    rows = db.execute(
        """
        SELECT pp.id, pp.key, pp.label
        FROM bio_paragraph_requirements bpr
        JOIN plot_points pp ON pp.id = bpr.plot_id
        WHERE bpr.paragraph_id = ?
        ORDER BY pp.id
        """,
        (paragraph_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_bio_view(db: sqlite3.Connection, character_id: int, reader_id: int | None) -> dict[str, Any]:
    """按连续前缀规则生成小传视图。

    返回的 paragraphs 中，被截断之后的段落 body 一律为 None（不下发正文）。
    """
    character = db.execute(
        "SELECT * FROM characters WHERE id = ?", (character_id,)
    ).fetchone()
    if character is None:
        raise NotFound(f"character {character_id} not found")

    empty = {
        "character": dict(character),
        "revision": None,
        "revision_no": None,
        "paragraphs": [],
        "total_paragraphs": 0,
        "visible_count": 0,
        "cutoff_ord": None,
        "blocked_requirements": [],
    }

    revision = None
    if character["current_revision_id"]:
        revision = db.execute(
            "SELECT * FROM bio_revisions WHERE id = ?",
            (character["current_revision_id"],),
        ).fetchone()
    if revision is None:
        return empty

    paragraphs = db.execute(
        "SELECT * FROM bio_paragraphs WHERE revision_id = ? ORDER BY ord",
        (revision["id"],),
    ).fetchall()

    known = known_plot_ids(db, reader_id) if reader_id is not None else set()

    views: list[dict[str, Any]] = []
    first_blocked_index: int | None = None
    blocked_req_ids: list[int] = []

    for index, para in enumerate(paragraphs):
        reqs = _paragraph_requirements(db, para["id"])
        req_ids = [r["id"] for r in reqs]
        satisfied = all(pid in known for pid in req_ids)

        if first_blocked_index is None and not satisfied:
            first_blocked_index = index
            blocked_req_ids = [pid for pid in req_ids if pid not in known]

        visible = first_blocked_index is None or index < first_blocked_index
        views.append(
            {
                "ord": para["ord"],
                "index": index,
                "visible": visible,
                # 关键：不可见段落的正文不离开服务端
                "body": para["body"] if visible else None,
                "requirements": reqs if visible else reqs,  # 条件元数据可用于提示
                "requirement_plot_ids": req_ids,
                "missing_plot_ids": [pid for pid in req_ids if pid not in known],
            }
        )

    visible_count = sum(1 for v in views if v["visible"])
    cutoff_ord = None
    if first_blocked_index is not None:
        cutoff_ord = views[first_blocked_index]["ord"]

    return {
        "character": dict(character),
        "revision": dict(revision),
        "revision_no": revision["revision_no"],
        "paragraphs": views,
        "total_paragraphs": len(views),
        "visible_count": visible_count,
        "cutoff_ord": cutoff_ord,
        "blocked_requirements": blocked_req_ids,
        "known_plot_ids": sorted(known),
    }


def bio_unlock_hint(db: sqlite3.Connection, view: dict[str, Any]) -> list[dict[str, Any]]:
    """截断处缺失情节的章节出处（供读者去读对应版本）。"""
    return plot_sources(db, view.get("blocked_requirements") or [])


# ---------------------------------------------------------------- 编辑写入

def _validate_plot_ids(db: sqlite3.Connection, work_id: int, plot_ids: Iterable[int]) -> list[int]:
    ids = list(dict.fromkeys(int(pid) for pid in plot_ids))
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT id FROM plot_points WHERE work_id = ? AND id IN ({placeholders})",
        [work_id, *ids],
    ).fetchall()
    found = {r["id"] for r in rows}
    missing = [pid for pid in ids if pid not in found]
    if missing:
        raise ValidationError(f"情节不存在或不属于该作品: {missing}")
    return ids


def create_work(db: sqlite3.Connection, slug: str, title: str, tagline: str = "", description: str = "") -> int:
    if not title or not title.strip():
        raise ValidationError("作品标题不能为空")
    slug = (slug or "").strip() or f"work-{__import__('uuid').uuid4().hex[:8]}"
    try:
        cur = db.execute(
            "INSERT INTO works (slug, title, tagline, description) VALUES (?,?,?,?)",
            (slug, title.strip(), tagline.strip(), description.strip()),
        )
        db.commit()
    except sqlite3.IntegrityError as exc:
        raise ValidationError(f"作品 slug 已存在: {slug}") from exc
    return cur.lastrowid


def create_plot(db: sqlite3.Connection, work_id: int, key: str, label: str, description: str = "") -> int:
    if not db.execute("SELECT 1 FROM works WHERE id=?", (work_id,)).fetchone():
        raise NotFound(f"work {work_id} not found")
    if not label or not label.strip():
        raise ValidationError("情节名称不能为空")
    key = (key or "").strip() or f"plot-{__import__('uuid').uuid4().hex[:8]}"
    try:
        cur = db.execute(
            "INSERT INTO plot_points (work_id, key, label, description) VALUES (?,?,?,?)",
            (work_id, key, label.strip(), description.strip()),
        )
        db.commit()
    except sqlite3.IntegrityError as exc:
        raise ValidationError(f"该作品下情节 key 已存在: {key}") from exc
    return cur.lastrowid


def create_chapter(db: sqlite3.Connection, work_id: int, title: str, slug: str = "", ord_no: int | None = None) -> int:
    if not db.execute("SELECT 1 FROM works WHERE id=?", (work_id,)).fetchone():
        raise NotFound(f"work {work_id} not found")
    if not title or not title.strip():
        raise ValidationError("章节标题不能为空")
    slug = (slug or "").strip() or f"chapter-{__import__('uuid').uuid4().hex[:8]}"
    if ord_no is None:
        row = db.execute("SELECT COALESCE(MAX(ord),0)+1 AS n FROM chapters WHERE work_id=?", (work_id,)).fetchone()
        ord_no = row["n"]
    try:
        cur = db.execute(
            "INSERT INTO chapters (work_id, slug, title, ord) VALUES (?,?,?,?)",
            (work_id, slug, title.strip(), ord_no),
        )
        db.commit()
    except sqlite3.IntegrityError as exc:
        raise ValidationError(f"该作品下章节 slug 已存在: {slug}") from exc
    return cur.lastrowid


def add_chapter_version(
    db: sqlite3.Connection,
    chapter_id: int,
    body: str,
    label: str = "",
    plot_ids: Iterable[int] | None = None,
    title: str | None = None,
    change_note: str = "",
) -> int:
    """为章节新增一个版本并标明本版揭晓的情节；同时把章节当前版本指针切到新版。"""
    chapter = db.execute("SELECT * FROM chapters WHERE id=?", (chapter_id,)).fetchone()
    if chapter is None:
        raise NotFound(f"chapter {chapter_id} not found")
    if body is None or not body.strip():
        raise ValidationError("章节正文不能为空")
    plot_ids = _validate_plot_ids(db, chapter["work_id"], plot_ids or [])

    with db:  # 事务：版本行 + 揭晓关系 + 当前指针 一起提交
        next_no = db.execute(
            "SELECT COALESCE(MAX(version_no),0)+1 AS n FROM chapter_versions WHERE chapter_id=?",
            (chapter_id,),
        ).fetchone()["n"]
        cur = db.execute(
            """
            INSERT INTO chapter_versions (chapter_id, version_no, label, title, body, change_note)
            VALUES (?,?,?,?,?,?)
            """,
            (
                chapter_id,
                next_no,
                (label or "").strip(),
                (title or chapter["title"]).strip(),
                body.strip(),
                (change_note or "").strip(),
            ),
        )
        version_id = cur.lastrowid
        db.executemany(
            "INSERT OR IGNORE INTO chapter_version_plots (chapter_version_id, plot_id) VALUES (?,?)",
            [(version_id, pid) for pid in plot_ids],
        )
        db.execute(
            "UPDATE chapters SET current_version_id = ? WHERE id = ?",
            (version_id, chapter_id),
        )
    return version_id


def retract_version(db: sqlite3.Connection, version_id: int) -> dict[str, Any]:
    """撤下一个误发的章节版本（软撤下）。

    - 版本行、分享 URL、历史已读记录全部保留：原页面改为撤下提示页；
    - 单事务内置 ``retracted_at``，并把章节当前指针重算为版本号最高的
      仍可读版本；本章已无可读版本时指针置空（读者入口显示「暂无可读版本」）；
    - 幂等：对已撤下版本重复调用不会改变撤下时间，只重算一次指针。

    与 ``mark_read`` 的撞车串行化由 SQLite 写锁 + 条件 INSERT 保证，
    详见 ``mark_read`` 的说明。
    """
    version = db.execute(
        "SELECT * FROM chapter_versions WHERE id = ?", (version_id,)
    ).fetchone()
    if version is None:
        raise NotFound(f"chapter version {version_id} not found")

    chapter_id = version["chapter_id"]
    already_retracted = version["retracted_at"] is not None

    with db:  # 撤下标记 + 章节指针重算 原子提交
        db.execute(
            "UPDATE chapter_versions "
            "SET retracted_at = COALESCE(retracted_at, datetime('now')) "
            "WHERE id = ?",
            (version_id,),
        )
        latest = latest_readable_version(db, chapter_id)
        new_pointer = latest["id"] if latest is not None else None
        db.execute(
            "UPDATE chapters SET current_version_id = ? WHERE id = ?",
            (new_pointer, chapter_id),
        )

    updated = db.execute(
        "SELECT id, chapter_id, version_no, retracted_at FROM chapter_versions WHERE id = ?",
        (version_id,),
    ).fetchone()
    return {
        "version_id": version_id,
        "chapter_id": chapter_id,
        "version_no": updated["version_no"],
        "retracted_at": updated["retracted_at"],
        "already_retracted": already_retracted,
        "new_current_version_id": new_pointer,
    }


def create_character(
    db: sqlite3.Connection,
    work_id: int,
    name: str,
    slug: str = "",
    role: str = "",
    summary: str = "",
) -> int:
    if not db.execute("SELECT 1 FROM works WHERE id=?", (work_id,)).fetchone():
        raise NotFound(f"work {work_id} not found")
    if not name or not name.strip():
        raise ValidationError("角色姓名不能为空")
    slug = (slug or "").strip() or f"char-{__import__('uuid').uuid4().hex[:8]}"
    try:
        cur = db.execute(
            "INSERT INTO characters (work_id, slug, name, role, summary) VALUES (?,?,?,?,?)",
            (work_id, slug, name.strip(), role.strip(), summary.strip()),
        )
        db.commit()
    except sqlite3.IntegrityError as exc:
        raise ValidationError(f"该作品下角色 slug 已存在: {slug}") from exc
    return cur.lastrowid


def save_bio_revision(
    db: sqlite3.Connection,
    character_id: int,
    paragraphs: list[dict[str, Any]],
    note: str = "",
) -> dict[str, Any]:
    """保存小传新修订。

    paragraphs: [{"body": str, "requirement_plot_ids": [int, ...]}, ...]
    正文与每段条件在同一事务写入，最后原子切换 current_revision_id。
    """
    character = db.execute("SELECT * FROM characters WHERE id=?", (character_id,)).fetchone()
    if character is None:
        raise NotFound(f"character {character_id} not found")
    if not isinstance(paragraphs, list) or not paragraphs:
        raise ValidationError("小传至少需要一个段落")

    normalized: list[tuple[str, list[int]]] = []
    for index, item in enumerate(paragraphs):
        if not isinstance(item, dict):
            raise ValidationError(f"第 {index + 1} 段格式错误")
        body = item.get("body") or ""
        if not str(body).strip():
            raise ValidationError(f"第 {index + 1} 段正文不能为空")
        reqs = _validate_plot_ids(db, character["work_id"], item.get("requirement_plot_ids") or [])
        normalized.append((str(body).strip(), reqs))

    with db:
        next_no = db.execute(
            "SELECT COALESCE(MAX(revision_no),0)+1 AS n FROM bio_revisions WHERE character_id=?",
            (character_id,),
        ).fetchone()["n"]
        rev_cur = db.execute(
            "INSERT INTO bio_revisions (character_id, revision_no, note) VALUES (?,?,?)",
            (character_id, next_no, (note or "").strip()),
        )
        revision_id = rev_cur.lastrowid

        for ord_no, (body, req_ids) in enumerate(normalized):
            p_cur = db.execute(
                "INSERT INTO bio_paragraphs (revision_id, ord, body) VALUES (?,?,?)",
                (revision_id, ord_no, body),
            )
            paragraph_id = p_cur.lastrowid
            db.executemany(
                "INSERT OR IGNORE INTO bio_paragraph_requirements (paragraph_id, plot_id) VALUES (?,?)",
                [(paragraph_id, pid) for pid in req_ids],
            )

        # 原子切换：此后所有读者立即读到新正文 + 新条件
        db.execute(
            "UPDATE characters SET current_revision_id = ? WHERE id = ?",
            (revision_id, character_id),
        )

    return {"revision_id": revision_id, "revision_no": next_no, "paragraph_count": len(normalized)}
