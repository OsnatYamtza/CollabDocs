"""Cross-cutting pipeline, registered once for every request.

Order:
  1. request ID + start timer
  2. token check (protected paths only)
  3. route handler
  4. error mapping (one table: error type -> status, code, uniform envelope)
  5. response headers, metrics, log line
"""
import json
import sys
import time
import uuid
from datetime import datetime, timezone

from flask import g, jsonify, request
from werkzeug.exceptions import HTTPException

from .infrastructure import metrics
from .domain.errors import (
    CollaboratorNotFound,
    InvalidContent,
    InvalidShare,
    InvalidTitle,
    PermissionDenied,
    VersionConflict,
    VersionNotFound,
)
from .errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationError,
)
from .presenters import document_json

# Review point: protection is by path prefix. A new route outside these prefixes
# is public unless it is added here
PROTECTED_PREFIXES = ("/api/documents", "/api/auth/logout", "/api/auth/me")

# The one error table (Phase 5, Decision 3): error type -> (HTTP status, code)
ERROR_TABLE = {
    ValidationError: (400, "invalid_input"),
    InvalidTitle: (400, "rule_violation"),
    InvalidContent: (400, "rule_violation"),
    InvalidShare: (400, "rule_violation"),
    AuthenticationError: (401, "unauthenticated"),
    PermissionDenied: (403, "permission_denied"),
    NotFoundError: (404, "not_found"),
    CollaboratorNotFound: (404, "not_found"),
    VersionNotFound: (404, "not_found"),
    ConflictError: (409, "conflict"),
    VersionConflict: (409, "conflict"),
    ServiceUnavailableError: (503, "unavailable"),
}


def error_details(e):
    """Extra information for some errors; empty for the rest."""
    if isinstance(e, ValidationError) and e.fields:
        return {"fields": e.fields}
    if isinstance(e, ConflictError) and e.current is not None:
        return {"current": document_json(e.current)}
    return {}


# Builds the uniform error body: message, code, request id, optional details
def envelope(message, code, details=None):
    body = {"error": message, "code": code, "requestId": g.get("request_id")}
    if details:
        body["details"] = details
    return body


# Registers the request pipeline hooks on the app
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
            # Read the bearer token from the Authorization header
            header = request.headers.get("Authorization", "")
            token = header[len("Bearer "):] if header.startswith("Bearer ") else ""
            # The user id comes only from the signed token, never from the request body
            g.user_id = auth.verify_token(token)
            if g.user_id is None:
                raise AuthenticationError("authentication required")

    # 4. Error mapping: one table, one envelope
    @app.errorhandler(Exception)
    def map_error(e):
        # 404, 405 and other HTTP errors keep Flask's normal response
        if isinstance(e, HTTPException):
            return e
        # Looked up by exact type: a new subclass of a listed error is not matched
        # and falls through to 500 until it is added to ERROR_TABLE
        mapped = ERROR_TABLE.get(type(e))
        # Known error type: answer with its status, code and details
        if mapped is not None:
            status, code = mapped
            if isinstance(e, ServiceUnavailableError):
                g.error = "database unreachable"
            return jsonify(envelope(e.message, code, error_details(e))), status
        # Unexpected error: the details go to the log line only; the client gets a generic message
        metrics.count_exception(type(e).__name__)
        g.error = f"{type(e).__name__}: {e}"
        return jsonify(envelope("internal error", "internal")), 500

    # 5. Headers, metrics, log line
    @app.after_request
    def finish_request(response):
        # Measure the duration and add the tracing headers
        duration = time.perf_counter() - g.start
        duration_ms = round(duration * 1000)
        response.headers["X-Request-ID"] = g.request_id
        response.headers["X-Response-Time"] = f"{duration_ms}ms"

        # Prometheus scrapes are neither counted nor logged
        if request.path == "/prometheus":
            return response

        # Count the request in the metrics
        status = response.status_code
        metrics.record_request(request.method, status, duration)

        # Docker calls /healthz every 10 seconds; log only when it fails
        if request.path == "/healthz" and status == 200:
            return response

        # Build and write one JSON log line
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
