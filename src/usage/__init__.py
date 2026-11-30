import os

from flask import Flask
from flask_sqlalchemy import SQLAlchemy

from platform_http import configure_http

db = SQLAlchemy()


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL"),
        TENANTS_SERVICE_URL=os.getenv("TENANTS_SERVICE_URL", ""),
        SUBSCRIPTIONS_SERVICE_URL=os.getenv("SUBSCRIPTIONS_SERVICE_URL", ""),
        SUBSCRIPTIONS_INTERNAL_TOKEN=os.getenv("SUBSCRIPTIONS_INTERNAL_TOKEN", ""),
        REQUEST_TIMEOUT_SECONDS=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "2")),
    )
    if config is not None:
        app.config.update(config)

    db.init_app(app)
    configure_http(app)

    from .routes import api

    app.register_blueprint(api)
    return app
