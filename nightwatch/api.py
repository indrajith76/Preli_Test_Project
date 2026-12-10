"""Flask application factory and HTTP endpoints for Night Watch."""

from __future__ import annotations

import json
import os
from typing import Any

from flask import Flask, Response, jsonify, request

from nightwatch.errors import ApiError, MalformedJsonError
from nightwatch.session_manager import SessionManager


def _reject_json_constant(val: str) -> Any:
    raise ValueError(f"Invalid JSON constant: {val}")


def create_app(db_path: str | None = None) -> Flask:
    """Create and configure the Night Watch Flask application."""
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.json.sort_keys = False

    resolved_db = db_path or os.environ.get("NIGHTWATCH_DB_PATH", "instance/nightwatch.db")
    manager = SessionManager(db_path=resolved_db)
    app.extensions["session_manager"] = manager

    @app.get("/health")
    def health() -> tuple[Response, int]:
        return jsonify({"status": "ok"}), 200

    @app.post("/decide")
    def decide() -> tuple[Response, int]:
        raw_bytes = request.get_data(cache=False)
        if not raw_bytes:
            raise MalformedJsonError("Empty request body")
        try:
            raw_text = raw_bytes.decode("utf-8")
            payload = json.loads(raw_text, parse_constant=_reject_json_constant)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise MalformedJsonError("Request body is not valid JSON") from exc

        if not isinstance(payload, dict):
            raise MalformedJsonError("Request JSON must be an object")

        body, status = manager.handle_event(payload)
        return jsonify(body), status

    @app.errorhandler(ApiError)
    def handle_api_error(err: ApiError) -> tuple[Response, int]:
        body, status = err.to_response()
        return jsonify(body), status

    @app.errorhandler(404)
    def handle_not_found(_err: Any) -> tuple[Response, int]:
        return jsonify({"error": "NOT_FOUND"}), 404

    @app.errorhandler(405)
    def handle_method_not_allowed(_err: Any) -> tuple[Response, int]:
        return jsonify({"error": "METHOD_NOT_ALLOWED"}), 405

    @app.errorhandler(500)
    def handle_internal_error(_err: Any) -> tuple[Response, int]:
        return jsonify({"error": "INTERNAL_ERROR"}), 500

    return app
