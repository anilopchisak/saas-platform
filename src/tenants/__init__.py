import os

from flask import Flask
from flask_sqlalchemy import SQLAlchemy

from platform_http import configure_http

db = SQLAlchemy()


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL"))
    if config is not None:
        app.config.update(config)

    db.init_app(app)
    configure_http(app)

    from .routes import api

    app.register_blueprint(api)
    return app
