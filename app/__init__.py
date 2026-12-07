"""Flask 应用工厂。"""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from .db import close_db, init_db
from .filters import register_filters
from .identity import set_reader_cookie

BASE_DIR = Path(__file__).resolve().parent.parent


def make_config() -> dict:
    return {
        "DATABASE_PATH": os.environ.get("DATABASE_PATH", str(BASE_DIR / "data" / "serial.db")),
        "SECRET_KEY": os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production"),
        # 非空时编辑台需要密码（会话）或 X-Editor-Token；为空则演示模式直接开放
        "EDITOR_PASSWORD": os.environ.get("EDITOR_PASSWORD", ""),
        # 直接用 python wsgi.py 本地运行时自动播种；容器入口显式 python -m app.seed 后关闭
        "AUTO_SEED": os.environ.get("AUTO_SEED", "1") not in ("0", "false", "False", ""),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "MAX_CONTENT_LENGTH": 4 * 1024 * 1024,
    }


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(make_config())
    if test_config:
        app.config.update(test_config)

    # 1) 建表（幂等）
    init_db(app.config["DATABASE_PATH"])

    # 2) 首次启动写入演示数据
    if app.config.get("AUTO_SEED", True):
        from .db import connect
        from .seed import seed_demo

        db = connect(app.config["DATABASE_PATH"])
        try:
            seed_demo(db)
        finally:
            db.close()

    app.teardown_appcontext(close_db)
    app.after_request(set_reader_cookie)

    register_filters(app)

    from .routes.public import bp as public_bp
    from .routes.editor import bp as editor_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(editor_bp)

    _register_error_handlers(app)

    return app


def _register_error_handlers(app: Flask) -> None:
    from flask import jsonify, render_template, request

    def wants_json() -> bool:
        return request.path.startswith("/api/") or request.is_json or (
            "application/json" in request.headers.get("Accept", "")
            and "text/html" not in request.headers.get("Accept", "")
        )

    @app.errorhandler(404)
    def not_found(_err):
        if wants_json():
            return jsonify({"ok": False, "error": "not_found"}), 404
        return render_template("404.html"), 404

    @app.errorhandler(400)
    def bad_request(err):
        message = getattr(err, "description", "bad request")
        if wants_json():
            return jsonify({"ok": False, "error": "bad_request", "message": message}), 400
        return render_template("error.html", code=400, message=message), 400

    @app.errorhandler(401)
    def unauthorized(err):
        message = getattr(err, "description", "unauthorized")
        if wants_json():
            return jsonify({"ok": False, "error": "unauthorized", "message": message}), 401
        return render_template("error.html", code=401, message=message), 401
