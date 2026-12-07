"""编辑台路由：标明每版章节揭晓的情节、逐段设定小传前情、修改小传。

默认演示模式不设密码（EDITOR_PASSWORD 为空），编辑页直接可用；
设置 EDITOR_PASSWORD 后，浏览器走 /editor/login 会话，脚本可用 X-Editor-Token。
"""
from __future__ import annotations

import hmac
from functools import wraps

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from .. import services
from ..db import get_db

bp = Blueprint("editor", __name__, url_prefix="/editor")


# ---------------------------------------------------------------- 鉴权

def editor_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        password = current_app.config.get("EDITOR_PASSWORD") or ""
        if password:
            token = request.headers.get("X-Editor-Token", "")
            authed = session.get("editor_authed") is True
            if not (authed or hmac.compare_digest(token, password)):
                if request.is_json or request.path.startswith("/editor/api/") or wants_json():
                    return jsonify({"ok": False, "error": "unauthorized"}), 401
                return redirect(url_for("editor.login", next=request.path))
        return view(*args, **kwargs)

    return wrapper


def wants_json() -> bool:
    if request.is_json or request.args.get("format") == "json":
        return True
    accept = request.headers.get("Accept", "")
    return "application/json" in accept and "text/html" not in accept


def bad_request(message: str):
    if wants_json() or request.is_json:
        return jsonify({"ok": False, "error": "validation", "message": message}), 400
    flash(message, "error")
    return None


def field(name: str, default: str = "") -> str:
    """同时从 JSON body 与表单取标量字段。"""
    if request.is_json:
        data = request.get_json(silent=True) or {}
        value = data.get(name, default)
        return "" if value is None else str(value)
    return request.form.get(name, default)


def id_list(name: str) -> list[int]:
    """取 id 列表：JSON 数组 / 表单多值（plot_ids、reqs_i 等）。"""
    if request.is_json:
        data = request.get_json(silent=True) or {}
        raw = data.get(name, []) or []
        if isinstance(raw, str):
            raw = [x for x in raw.split(",") if x.strip()]
        return [int(x) for x in raw]
    return [int(x) for x in request.form.getlist(name) if str(x).strip()]


# ---------------------------------------------------------------- 登录

@bp.get("/login")
def login():
    if session.get("editor_authed"):
        return redirect(url_for("editor.dashboard"))
    return render_template("editor_login.html")


@bp.post("/login")
def login_submit():
    password = current_app.config.get("EDITOR_PASSWORD") or ""
    submitted = request.form.get("password", "")
    if password and hmac.compare_digest(submitted, password):
        session["editor_authed"] = True
        session.permanent = True
        nxt = request.form.get("next") or url_for("editor.dashboard")
        if not nxt.startswith("/") or nxt.startswith("//"):
            nxt = url_for("editor.dashboard")
        return redirect(nxt)
    if wants_json():
        return jsonify({"ok": False, "error": "bad_password"}), 401
    return render_template("editor_login.html", error="编辑密码不正确"), 401


@bp.post("/logout")
def logout():
    session.pop("editor_authed", None)
    return redirect(url_for("editor.login"))


# ---------------------------------------------------------------- 仪表盘

@bp.get("/")
@editor_required
def dashboard():
    db = get_db()
    works = db.execute("SELECT * FROM works ORDER BY id").fetchall()
    work_data = []
    for work in works:
        plots = db.execute(
            "SELECT * FROM plot_points WHERE work_id = ? ORDER BY id", (work["id"],)
        ).fetchall()
        chapters = db.execute(
            "SELECT * FROM chapters WHERE work_id = ? ORDER BY ord, id", (work["id"],)
        ).fetchall()
        chapter_data = []
        for ch in chapters:
            versions = db.execute(
                "SELECT * FROM chapter_versions WHERE chapter_id = ? ORDER BY version_no DESC",
                (ch["id"],),
            ).fetchall()
            plot_map = {
                v["id"]: [p["id"] for p in services.version_plots(db, v["id"])]
                for v in versions
            }
            chapter_data.append({"chapter": ch, "versions": versions, "plot_map": plot_map})
        characters = db.execute(
            "SELECT * FROM characters WHERE work_id = ? ORDER BY ord, id", (work["id"],)
        ).fetchall()
        character_data = []
        for char in characters:
            rev = None
            if char["current_revision_id"]:
                rev = db.execute(
                    "SELECT * FROM bio_revisions WHERE id = ?", (char["current_revision_id"],)
                ).fetchone()
            para_count = 0
            if rev:
                para_count = db.execute(
                    "SELECT COUNT(*) AS n FROM bio_paragraphs WHERE revision_id = ?",
                    (rev["id"],),
                ).fetchone()["n"]
            character_data.append({"character": char, "revision": rev, "paragraph_count": para_count})
        work_data.append(
            {
                "work": work,
                "plots": plots,
                "chapters": chapter_data,
                "characters": character_data,
            }
        )
    return render_template("editor_dashboard.html", work_data=work_data,
                           editor_password_enabled=bool(current_app.config.get("EDITOR_PASSWORD")))


# ---------------------------------------------------------------- 作品 / 情节 / 章节 / 角色

@bp.post("/works")
@editor_required
def create_work():
    try:
        new_id = services.create_work(
            get_db(),
            slug=field("slug"),
            title=field("title"),
            tagline=field("tagline"),
            description=field("description"),
        )
    except (services.ValidationError, services.NotFound) as exc:
        resp = bad_request(str(exc))
        return resp if resp is not None else redirect(url_for("editor.dashboard"))
    if wants_json():
        return jsonify({"ok": True, "id": new_id})
    flash("作品已创建", "success")
    return redirect(url_for("editor.dashboard"))


@bp.post("/plots")
@editor_required
def create_plot():
    try:
        work_id = int(field("work_id"))
        new_id = services.create_plot(
            get_db(), work_id, key=field("key"), label=field("label"), description=field("description")
        )
    except (services.ValidationError, services.NotFound, ValueError) as exc:
        resp = bad_request(str(exc))
        return resp if resp is not None else redirect(url_for("editor.dashboard"))
    if wants_json():
        return jsonify({"ok": True, "id": new_id})
    flash("情节已登记", "success")
    return redirect(url_for("editor.dashboard"))


@bp.post("/chapters")
@editor_required
def create_chapter():
    try:
        new_id = services.create_chapter(
            get_db(), work_id=int(field("work_id")), title=field("title"), slug=field("slug")
        )
    except (services.ValidationError, services.NotFound, ValueError) as exc:
        resp = bad_request(str(exc))
        return resp if resp is not None else redirect(url_for("editor.dashboard"))
    if wants_json():
        return jsonify({"ok": True, "id": new_id})
    flash("章节已创建，请为它添加第一个版本", "success")
    return redirect(url_for("editor.chapter_editor", chapter_id=new_id))


@bp.get("/chapters/<int:chapter_id>")
@editor_required
def chapter_editor(chapter_id: int):
    db = get_db()
    chapter = db.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
    if chapter is None:
        from flask import abort

        abort(404)
    work = db.execute("SELECT * FROM works WHERE id = ?", (chapter["work_id"],)).fetchone()
    plots = db.execute(
        "SELECT * FROM plot_points WHERE work_id = ? ORDER BY id", (chapter["work_id"],)
    ).fetchall()
    versions = db.execute(
        "SELECT * FROM chapter_versions WHERE chapter_id = ? ORDER BY version_no DESC",
        (chapter_id,),
    ).fetchall()
    version_plots_map = {}
    for v in versions:
        version_plots_map[v["id"]] = [p["id"] for p in services.version_plots(db, v["id"])]
    return render_template(
        "editor_chapter.html",
        chapter=chapter,
        work=work,
        plots=plots,
        versions=versions,
        version_plots_map=version_plots_map,
    )


@bp.post("/chapters/<int:chapter_id>/versions")
@editor_required
def add_version(chapter_id: int):
    plot_ids = id_list("plot_ids")
    try:
        new_id = services.add_chapter_version(
            get_db(),
            chapter_id,
            body=field("body"),
            label=field("label"),
            plot_ids=plot_ids,
            title=field("title") or None,
            change_note=field("change_note"),
        )
    except (services.ValidationError, services.NotFound, ValueError) as exc:
        resp = bad_request(str(exc))
        return resp if resp is not None else redirect(
            url_for("editor.chapter_editor", chapter_id=chapter_id)
        )
    if wants_json():
        db = get_db()
        return jsonify(
            {
                "ok": True,
                "version_id": new_id,
                "version": dict(db.execute(
                    "SELECT * FROM chapter_versions WHERE id = ?", (new_id,)
                ).fetchone()),
                "plot_ids": plot_ids,
            }
        )
    flash(f"新版本已保存，本版揭晓情节已标明；读者打开旧版本仍可登记已读", "success")
    return redirect(url_for("editor.chapter_editor", chapter_id=chapter_id))


@bp.post("/chapters/versions/<int:version_id>/retract")
@editor_required
def retract_version(version_id: int):
    """撤下误发的章节版本：原链接保留为撤下提示页，正文停止下发。

    表单提交后回到该章版本管理页；JSON/API 提交返回撤下结果
    （含重算后的章节最高可读版本指针）。
    """
    db = get_db()
    try:
        result = services.retract_version(db, version_id)
    except services.NotFound:
        if wants_json() or request.is_json:
            return jsonify({"ok": False, "error": "version_not_found"}), 404
        abort(404)

    if wants_json() or request.is_json:
        return jsonify({"ok": True, **result})

    flash(
        f"已撤下 v{result['version_no']}：原版本页与分享链接改为撤下提示、章节 API 不再返回正文；"
        f"章节入口与首页已指向版本号最高的可读版本"
        + ("；本章已无可读版本，读者入口显示「暂无可读版本」"
           if result["new_current_version_id"] is None else "。"),
        "success",
    )
    return redirect(url_for("editor.chapter_editor", chapter_id=result["chapter_id"]))


@bp.post("/characters")
@editor_required
def create_character():
    try:
        new_id = services.create_character(
            get_db(),
            work_id=int(field("work_id")),
            name=field("name"),
            slug=field("slug"),
            role=field("role"),
            summary=field("summary"),
        )
    except (services.ValidationError, services.NotFound, ValueError) as exc:
        resp = bad_request(str(exc))
        return resp if resp is not None else redirect(url_for("editor.dashboard"))
    if wants_json():
        return jsonify({"ok": True, "id": new_id})
    flash("角色已创建，请为小传撰写第一段并设定前情", "success")
    return redirect(url_for("editor.bio_editor", character_id=new_id))


# ---------------------------------------------------------------- 小传改稿

@bp.get("/characters/<int:character_id>/bio")
@editor_required
def bio_editor(character_id: int):
    db = get_db()
    char = db.execute("SELECT * FROM characters WHERE id = ?", (character_id,)).fetchone()
    if char is None:
        from flask import abort

        abort(404)
    work = db.execute("SELECT * FROM works WHERE id = ?", (char["work_id"],)).fetchone()
    plots = db.execute(
        "SELECT * FROM plot_points WHERE work_id = ? ORDER BY id", (char["work_id"],)
    ).fetchall()
    revisions = db.execute(
        "SELECT * FROM bio_revisions WHERE character_id = ? ORDER BY revision_no DESC",
        (character_id,),
    ).fetchall()

    current_paragraphs = []
    if char["current_revision_id"]:
        paras = db.execute(
            "SELECT * FROM bio_paragraphs WHERE revision_id = ? ORDER BY ord",
            (char["current_revision_id"],),
        ).fetchall()
        for p in paras:
            reqs = db.execute(
                "SELECT plot_id FROM bio_paragraph_requirements WHERE paragraph_id = ?",
                (p["id"],),
            ).fetchall()
            current_paragraphs.append(
                {"body": p["body"], "req_ids": {r["plot_id"] for r in reqs}}
            )

    return render_template(
        "editor_bio.html",
        char=char,
        work=work,
        plots=plots,
        revisions=revisions,
        paragraphs=current_paragraphs,
    )


def _parse_bio_payload() -> tuple[list[dict], str]:
    """把 JSON 或表单解析成段落列表。"""
    if request.is_json:
        data = request.get_json(silent=True) or {}
        raw_paras = data.get("paragraphs") or []
        paragraphs = []
        for item in raw_paras:
            reqs = item.get("requirement_plot_ids") or []
            if isinstance(reqs, str):
                reqs = [x for x in reqs.split(",") if x.strip()]
            paragraphs.append(
                {"body": item.get("body", ""), "requirement_plot_ids": [int(x) for x in reqs]}
            )
        return paragraphs, str(data.get("note", "") or "")

    bodies = request.form.getlist("bodies")
    paragraphs = []
    for index, body in enumerate(bodies):
        reqs = request.form.getlist(f"reqs_{index}")
        paragraphs.append(
            {"body": body, "requirement_plot_ids": [int(x) for x in reqs if str(x).strip()]}
        )
    return paragraphs, request.form.get("note", "")


@bp.post("/characters/<int:character_id>/bio")
@editor_required
def save_bio(character_id: int):
    try:
        paragraphs, note = _parse_bio_payload()
        result = services.save_bio_revision(get_db(), character_id, paragraphs, note=note)
    except (services.ValidationError, services.NotFound, ValueError) as exc:
        if wants_json() or request.is_json:
            return jsonify({"ok": False, "error": "validation", "message": str(exc)}), 400
        flash(f"小传保存失败：{exc}", "error")
        return redirect(url_for("editor.bio_editor", character_id=character_id))

    if wants_json() or request.is_json:
        db = get_db()
        char = db.execute("SELECT slug FROM characters WHERE id = ?", (character_id,)).fetchone()
        return jsonify(
            {
                "ok": True,
                **result,
                "character_slug": char["slug"] if char else None,
                "public_url": url_for("public.character", slug=char["slug"], _external=False)
                if char
                else None,
            }
        )

    flash(
        f"小传已保存为第 {result['revision_no']} 版：正文与逐段披露条件已一同生效",
        "success",
    )
    return redirect(url_for("editor.bio_editor", character_id=character_id))
