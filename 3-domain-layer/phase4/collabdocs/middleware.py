"""Cross-cutting pipeline, registered once for every request.

Order:
  1. request ID + start timer
  2. token check (protected paths only)
  3. route handler
  4. error mapping (typed or domain error -> status + JSON body)
  5. response headers, metrics, log line
"""
import json
import sys
import time
import uuid
from datetime import datetime, timezone

from flask import g, jsonify, request
from werkzeug.exceptions import HTTPException

from . import metrics
from .domain.errors import (
    CollaboratorNotFound,
    DomainError,
    InvalidContent,
    InvalidShare,
    InvalidTitle,
    PermissionDenied,
    VersionConflict,
    VersionNotFound,
)
from .errors import AppError, AuthenticationError, ServiceUnavailableError

PROTECTED_PREFIXES = ("/api/documents", "/api/auth/logout", "/api/auth/me")

# Domain error -> HTTP status (a broken business rule)
DOMAIN_STATUS = {
    InvalidTitle: 400,
    InvalidContent: 400,
    InvalidShare: 400,
    PermissionDenied: 403,
    CollaboratorNotFound: 404,
    VersionNotFound: 404,
    VersionConflict: 409,
}


def register_middleware(app, auth, instance_name):

    # 1. Request ID and timer
    @app.before_request
    def start_request():
        g.request_id = str(uuid.uuid4())
        g.start = time.perf_counter()

    # 2. Token check
    @app.before_request
    def check_token():
        if request.path.startswith(PROTECTED_PREFIXES):
            header = request.headers.get("Authorization", "")
            token = header[len("Bearer "):] if header.startswith("Bearer ") else ""
            g.user_id = auth.verify_token(token)
            if g.user_id is None:
                raise AuthenticationError("authentication required")

    # 4. Error mapping
    @app.errorhandler(Exception)
    def map_error(e):
        # 404, 405 and other HTTP errors keep Flask's normal response
        if isinstance(e, HTTPException):
            return e
        if isinstance(e, AppError):
            if isinstance(e, ServiceUnavailableError):
                g.error = "database unreachable"
            return jsonify(e.body()), e.status
        if isinstance(e, DomainError):
            return jsonify({"error": e.message}), DOMAIN_STATUS.get(type(e), 400)
        metrics.count_exception(type(e).__name__)
        g.error = f"{type(e).__name__}: {e}"
        return jsonify({"error": "internal error"}), 500

    # 5. Headers, metrics, log line
    @app.after_request
    def finish_request(response):
        duration = time.perf_counter() - g.start
        duration_ms = round(duration * 1000)
        response.headers["X-Request-ID"] = g.request_id
        response.headers["X-Response-Time"] = f"{duration_ms}ms"

        # Prometheus scrapes are neither counted nor logged
        if request.path == "/prometheus":
            return response

        status = response.status_code
        metrics.record_request(request.method, status, duration)

        # Docker calls /healthz every 10 seconds; log only when it fails
        if request.path == "/healthz" and status == 200:
            return response

        line = {
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "level": "error" if status >= 500 else "info",
            "instance": instance_name,
            "request_id": g.request_id,
            "user_id": g.get("user_id"),
            "method": request.method,
            "path": request.path,
            "status": status,
            "duration_ms": duration_ms,
        }
        if status >= 500:
            line["error"] = g.get("error", "server error")
        sys.stdout.write(json.dumps(line) + "\n")
        sys.stdout.flush()
        return response
