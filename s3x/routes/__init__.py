from __future__ import annotations

from flask import Flask


def register_blueprints(app: Flask) -> None:
    from .pages import pages_bp
    from .api import api_bp
    from .api_objects import api_objects_bp
    from .api_ops import api_ops_bp

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(api_objects_bp)
    app.register_blueprint(api_ops_bp)
