"""读者侧路由：首页、章节版本、人物小传、分享链接与 JSON API。"""
from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from .. import services
from ..db import get_db
from ..identity import resolve_reader

bp = Blueprint("public", __name__)


@bp.before_request
def _identify_reader():
    resolve_reader()


# ---------------------------------------------------------------- 工具

def wants_json() -> bool:
    if request.is_json or request.args.get("format") == "json":
        return True
    accept = request.headers.get("Accept", "")
    return "application/json" in accept and "text/html" not in accept


def safe_next(default: str) -> str:
    """只允许站内相对路径作为跳转目标，防开放重定向。"""
    nxt = request.form.get("next") or request.args.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    return default


def progress_payload(db, reader_id: int, **extra) -> dict:
    payload = {
        "ok": True,
        "read_version_ids": sorted(services.read_version_ids(db, reader_id)),
        "known_plot_ids": sorted(services.known_plot_ids(db, reader_id)),
    }
    payload.update(extra)
    return payload


# ---------------------------------------------------------------- 基础

@bp.get("/healthz")
def healthz():
    db = get_db()
    try:
        db.execute("SELECT 1").fetchone()
    except Exception as exc:  # pragma: no cover - 仅健康检查
        return jsonify({"ok": False, "error": str(exc)}), 500
    return jsonify({"ok": True})


@bp.get("/")
def index():
    db = get_db()
    reader_id = g.reader["id"]
    known = services.known_plot_ids(db, reader_id)
    read_vids = services.read_version_ids(db, reader_id)

    works = db.execute("SELECT * FROM works ORDER BY id").fetchall()
    work_cards = []
    for work in works:
        chapters = db.execute(
            "SELECT * FROM chapters WHERE work_id = ? ORDER BY ord, id", (work["id"],)
        ).fetchall()
        chapter_cards = []
        for ch in chapters:
            versions = db.execute(
                "SELECT id, version_no, label, title, created_at, retracted_at FROM chapter_versions "
                "WHERE chapter_id = ? ORDER BY version_no DESC",
                (ch["id"],),
            ).fetchall()
            read_count = sum(1 for v in versions if v["id"] in read_vids)
            current = None
            if ch["current_version_id"]:
                current = db.execute(
                    "SELECT * FROM chapter_versions WHERE id = ?",
                    (ch["current_version_id"],),
                ).fetchone()
            # 首页入口以「版本号最高的可读（未撤下）版本」为准
            latest = services.latest_readable_version(db, ch["id"])
            chapter_cards.append(
                {
                    "chapter": ch,
                    "versions": versions,
                    "current": current,
                    "latest": latest,
                    "read_count": read_count,
                }
            )

        characters = db.execute(
            "SELECT * FROM characters WHERE work_id = ? ORDER BY ord, id", (work["id"],)
        ).fetchall()
        character_cards = []
        for char in characters:
            view = services.get_bio_view(db, char["id"], reader_id)
            character_cards.append(
                {
                    "character": char,
                    "visible_count": view["visible_count"],
                    "total": view["total_paragraphs"],
                    "revision_no": view["revision_no"],
                }
            )

        work_cards.append(
            {"work": work, "chapters": chapter_cards, "characters": character_cards}
        )

    return render_template(
        "index.html",
        work_cards=work_cards,
        known_count=len(known),
        read_count=len(read_vids),
    )


# ---------------------------------------------------------------- 章节版本

@bp.get("/chapters/<int:chapter_id>")
def chapter_latest(chapter_id: int):
    db = get_db()
    ch = db.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
    if ch is None:
        abort(404)
    # 章节入口永远指向版本号最高的可读版本；全部撤下时显示「暂无可读版本」
    latest = services.latest_readable_version(db, chapter_id)
    if latest is None:
        return render_template("chapter_unavailable.html", chapter=ch), 200
    return redirect(
        url_for(
            "public.chapter_version",
            chapter_id=chapter_id,
            version_id=latest["id"],
        ),
        code=302,
    )


@bp.get("/chapters/<int:chapter_id>/versions/<int:version_id>")
def chapter_version(chapter_id: int, version_id: int, shared: bool = False):
    db = get_db()
    cv = services.get_chapter_version(db, chapter_id, version_id)
    if cv is None:
        abort(404)

    reader_id = g.reader["id"]
    read_vids = services.read_version_ids(db, reader_id)

    # 撤下版本：原 URL 与分享 URL 都保留，但只渲染撤下提示页（不输出正文/情节标注）
    if cv["retracted_at"] is not None:
        latest = services.latest_readable_version(db, chapter_id)
        return render_template(
            "chapter_withdrawn.html",
            cv=cv,
            is_read=version_id in read_vids,
            latest=latest,
            shared=shared,
            share_url=url_for(
                "public.share_chapter", version_id=version_id, _external=True
            ),
            canonical_url=url_for(
                "public.chapter_version",
                chapter_id=chapter_id,
                version_id=version_id,
                _external=True,
            ),
        )

    plots = services.version_plots(db, version_id)
    other_versions = db.execute(
        """
        SELECT cv.id, cv.version_no, cv.label, cv.created_at, cv.retracted_at,
               EXISTS(SELECT 1 FROM read_records rr
                      WHERE rr.chapter_version_id = cv.id AND rr.reader_id = ?) AS is_read
        FROM chapter_versions cv
        WHERE cv.chapter_id = ?
        ORDER BY cv.version_no DESC
        """,
        (reader_id, chapter_id),
    ).fetchall()

    return render_template(
        "chapter_version.html",
        cv=cv,
        plots=plots,
        is_read=version_id in read_vids,
        other_versions=other_versions,
        is_current=(cv["current_version_id"] == version_id),
        shared=shared,
        share_url=url_for(
            "public.share_chapter", version_id=version_id, _external=True
        ),
        canonical_url=url_for(
            "public.chapter_version",
            chapter_id=chapter_id,
            version_id=version_id,
            _external=True,
        ),
    )


@bp.get("/share/chapter/<int:version_id>")
def share_chapter(version_id: int):
    db = get_db()
    row = db.execute(
        "SELECT chapter_id FROM chapter_versions WHERE id = ?", (version_id,)
    ).fetchone()
    if row is None:
        abort(404)
    # 关键：分享页与普通页共用同一套按打开者 cookie 计算的进度判断
    return chapter_version(row["chapter_id"], version_id, shared=True)


def _change_read(version_id: int, mark: bool):
    db = get_db()
    reader_id = g.reader["id"]
    default_target = None
    cv = db.execute(
        "SELECT chapter_id FROM chapter_versions WHERE id = ?", (version_id,)
    ).fetchone()
    if cv is None:
        if wants_json():
            return jsonify({"ok": False, "error": "version_not_found"}), 404
        abort(404)
    default_target = url_for(
        "public.chapter_version", chapter_id=cv["chapter_id"], version_id=version_id
    )

    try:
        if mark:
            changed = services.mark_read(db, reader_id, version_id)
            action, flag = "read", "created"
        else:
            changed = services.unmark_read(db, reader_id, version_id)
            action, flag = "unread", "removed"
    except services.VersionRetracted:
        # 撤下与登记撞车、且撤下先生效：登记被退回，不留已读记录
        if wants_json():
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": "version_retracted",
                        "version_id": version_id,
                        "message": "该版本已撤下，登记未生效",
                    }
                ),
                410,
            )
        flash("该版本已被编辑撤下，来不及完成登记，请求已退回；请改读本章当前可读版本。", "error")
        return redirect(default_target)
    except services.NotFound:
        if wants_json():
            return jsonify({"ok": False, "error": "version_not_found"}), 404
        abort(404)

    if wants_json():
        return jsonify(
            progress_payload(
                db, reader_id, action=action, version_id=version_id, **{flag: changed}
            )
        )
    return redirect(safe_next(default_target))


@bp.post("/chapters/versions/<int:version_id>/read")
def mark_read(version_id: int):
    return _change_read(version_id, mark=True)


@bp.post("/chapters/versions/<int:version_id>/unread")
def unmark_read(version_id: int):
    return _change_read(version_id, mark=False)


# ---------------------------------------------------------------- 人物小传

@bp.get("/characters/<slug>")
def character(slug: str, shared: bool = False):
    db = get_db()
    char = services.get_character_by_slug(db, slug)
    if char is None:
        abort(404)

    view = services.get_bio_view(db, char["id"], g.reader["id"])
    hint = services.bio_unlock_hint(db, view)
    return render_template(
        "character.html",
        char=char,
        view=view,
        hint=hint,
        shared=shared,
        share_url=url_for("public.share_character", slug=slug, _external=True),
        canonical_url=url_for("public.character", slug=slug, _external=True),
    )


@bp.get("/share/character/<slug>")
def share_character(slug: str):
    return character(slug, shared=True)


# ---------------------------------------------------------------- JSON API

@bp.get("/api/progress")
def api_progress():
    db = get_db()
    return jsonify(progress_payload(db, g.reader["id"]))


@bp.get("/api/chapters/versions/<int:version_id>")
def api_version(version_id: int):
    db = get_db()
    cv = db.execute("SELECT * FROM chapter_versions WHERE id = ?", (version_id,)).fetchone()
    if cv is None:
        return jsonify({"ok": False, "error": "version_not_found"}), 404
    if cv["retracted_at"] is not None:
        # 撤下版本：API 不返回该版正文（410 Gone，响应体不含 body）
        latest = services.latest_readable_version(db, cv["chapter_id"])
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "version_retracted",
                    "version_id": version_id,
                    "retracted_at": cv["retracted_at"],
                    "latest_readable_version_id": latest["id"] if latest is not None else None,
                }
            ),
            410,
        )
    read_vids = services.read_version_ids(db, g.reader["id"])
    plots = services.version_plots(db, version_id)
    return jsonify(
        {
            "ok": True,
            "version": dict(cv),
            "plot_ids": [p["id"] for p in plots],
            "plots": [dict(p) for p in plots],
            "is_read": version_id in read_vids,
        }
    )


@bp.get("/api/characters/<slug>/bio")
def api_bio(slug: str):
    db = get_db()
    char = services.get_character_by_slug(db, slug)
    if char is None:
        return jsonify({"ok": False, "error": "character_not_found"}), 404
    view = services.get_bio_view(db, char["id"], g.reader["id"])
    return jsonify(
        {
            "ok": True,
            "character": {
                "id": char["id"],
                "slug": char["slug"],
                "name": char["name"],
                "role": char["role"],
                "summary": char["summary"],
                "work_slug": char["work_slug"],
            },
            "revision_no": view["revision_no"],
            "total_paragraphs": view["total_paragraphs"],
            "visible_count": view["visible_count"],
            "cutoff_ord": view["cutoff_ord"],
            "paragraphs": view["paragraphs"],
            "read_version_ids": sorted(services.read_version_ids(db, g.reader["id"])),
            "known_plot_ids": view["known_plot_ids"],
        }
    )
