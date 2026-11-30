import json
import logging
import re
from time import perf_counter
from uuid import uuid4

from flask import Flask, g, has_request_context, request, send_from_directory
from flask_swagger_ui import get_swaggerui_blueprint
from werkzeug.exceptions import HTTPException

CORRELATION_HEADER = "X-Correlation-ID"
VALID_CORRELATION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def correlation_headers() -> dict[str, str]:
    if has_request_context() and (correlation_id := g.get("correlation_id")):
        return {CORRELATION_HEADER: correlation_id}
    return {}


def mark_dependency_failure(service: str, code: str) -> None:
    g.dependency_failure = {"dependency": service, "error_code": code}


def configure_http(app: Flask) -> None:
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    app.logger.setLevel(logging.INFO)

    @app.get("/openapi.json")
    def openapi():
        return send_from_directory(app.root_path, "openapi.json")

    app.register_blueprint(
        get_swaggerui_blueprint(
            "/docs",
            "/openapi.json",
            config={"app_name": f"{app.name.title()} API", "validatorUrl": None},
        ),
        url_prefix="/docs",
    )

    @app.before_request
    def identify_request():
        provided = request.headers.get(CORRELATION_HEADER, "")
        g.correlation_id = (
            provided if VALID_CORRELATION_ID.fullmatch(provided) else uuid4().hex
        )
        g.request_started = perf_counter()

    @app.after_request
    def log_response(response):
        response.headers[CORRELATION_HEADER] = g.correlation_id
        fields = {
            "service": app.name,
            "correlation_id": g.correlation_id,
            "method": request.method,
            "route": request.url_rule.rule if request.url_rule is not None else None,
            "status": response.status_code,
            "duration_ms": round((perf_counter() - g.request_started) * 1000, 2),
        }
        fields.update(g.get("dependency_failure", {}))
        app.logger.info(json.dumps(fields))
        return response

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        response = error.get_response()
        message = error.description if error.code < 500 else "Internal server error."
        code = error.name.upper().replace(" ", "_")
        response.set_data(app.json.dumps({"error": {"code": code, "message": message}}))
        response.mimetype = "application/json"
        return response
