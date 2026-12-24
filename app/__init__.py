from flask import Flask
from app.config import Config
from app.db import init_db
from app.routes.webhook import webhook_bp


def create_app() -> Flask:
    app = Flask(__name__)
    cfg = Config()
    app.config["APP_CONFIG"] = cfg

    init_db(cfg.DB_PATH)
    app.register_blueprint(webhook_bp)
    return app