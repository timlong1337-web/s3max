"""S3X — Amazon S3 management and operations platform (Flask application factory)."""

from __future__ import annotations

from flask import Flask


def create_app(config_path: str | None = None, start_workers: bool = True) -> Flask:
    from .config import load_config
    from .logging_setup import setup_logging

    cfg = load_config(config_path)
    setup_logging()

    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config["JSON_SORT_KEYS"] = False
    app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 ** 3  # 5 GB streamed uploads

    from .database.database import init_db
    db = init_db(cfg.database_path)

    from .aws.session import get_session_manager
    sm = get_session_manager(db=db)

    from .services.handlers import register_all
    from .services.jobs import get_job_engine
    engine = get_job_engine(db)
    register_all(engine, sm, db)
    if start_workers:
        engine.start()

    app.extensions["s3x_db"] = db
    app.extensions["s3x_sm"] = sm
    app.extensions["s3x_engine"] = engine

    from .routes import register_blueprints
    register_blueprints(app)

    _register_template_helpers(app)
    return app


def _register_template_helpers(app: Flask) -> None:
    @app.template_filter("human_bytes")
    def human_bytes(n) -> str:
        try:
            n = float(n or 0)
        except (TypeError, ValueError):
            return "-"
        for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
            if abs(n) < 1024 or unit == "PB":
                return f"{n:,.1f} {unit}" if unit != "B" else f"{int(n)} B"
            n /= 1024
        return f"{n:,.1f} PB"

    @app.template_filter("human_count")
    def human_count(n) -> str:
        try:
            n = float(n or 0)
        except (TypeError, ValueError):
            return "-"
        if n >= 1e9:
            return f"{n / 1e9:.1f}B"
        if n >= 1e6:
            return f"{n / 1e6:.1f}M"
        if n >= 1e3:
            return f"{n / 1e3:.1f}K"
        return f"{int(n)}"
