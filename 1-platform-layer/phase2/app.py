import json
import os
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
import psycopg
from flask import Flask, g, jsonify, request, send_from_directory
from flask_socketio import ConnectionRefusedError, SocketIO, join_room
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from psycopg.rows import dict_row
from werkzeug.exceptions import HTTPException

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]
JWT_SECRET = os.environ["JWT_SECRET"]
INSTANCE_NAME = os.environ.get("INSTANCE_NAME", "local")
TOKEN_LIFETIME = timedelta(hours=24)

app = Flask(__name__, static_folder=PUBLIC_DIR, static_url_path="")

# Real-time: broadcasts go through Redis, so viewers on the other instance get them too
socketio = SocketIO(app, async_mode="threading", message_queue=REDIS_URL)

# Phase 1 metrics (JSON /metrics), kept in memory and shared by all threads
metrics_lock = threading.Lock()
started_at = time.time()
requests_total = 0
errors_5xx_total = 0
conflicts_409_total = 0
latencies_ms = deque(maxlen=1000)

# Prometheus metrics (/prometheus)
HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "status"])
HTTP_DURATION = Histogram("http_request_duration_seconds", "HTTP request duration", ["method"])
APP_EXCEPTIONS = Counter("app_exceptions_total", "Unhandled exceptions", ["exception"])
REALTIME_CONNECTIONS = Gauge("realtime_connections", "Open real-time connections")

# Which user each open real-time connection belongs to (socket id -> user id)
socket_users = {}
socket_users_lock = threading.Lock()


def connect():
    return psycopg.connect(DATABASE_URL, connect_timeout=1, row_factory=dict_row)


def utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_json(row):
    return {
        "id": str(row["id"]),
        "title": row["title"],
        "content": row["content"],
        "version": row["version"],
        "createdAt": utc(row["created_at"]),
        "updatedAt": utc(row["updated_at"]),
    }


def is_uuid(value):
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError):
        return False


def make_token(user):
    claims = {
        "sub": str(user["id"]),
        "email": user["email"],
        "exp": datetime.now(timezone.utc) + TOKEN_LIFETIME,
    }
    return jwt.encode(claims, JWT_SECRET, algorithm="HS256")


def user_from_token(token):
    """Returns the user id inside a valid token, or None."""
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except jwt.InvalidTokenError:  # also covers expired tokens
        return None
    return claims.get("sub")


def auth_response(user, status):
    user_json = {"id": str(user["id"]), "email": user["email"]}
    return jsonify({"token": make_token(user), "user": user_json}), status


# --- Request hooks: authentication, timing, metrics, logging ---

PROTECTED_PREFIXES = ("/api/documents", "/api/auth/logout", "/api/auth/me")


@app.before_request
def before():
    g.start = time.perf_counter()
    if request.path.startswith(PROTECTED_PREFIXES):
        header = request.headers.get("Authorization", "")
        token = header[len("Bearer "):] if header.startswith("Bearer ") else ""
        g.user_id = user_from_token(token)
        if g.user_id is None:
            return jsonify({"error": "authentication required"}), 401


@app.after_request
def record_request(response):
    global requests_total, errors_5xx_total, conflicts_409_total
    # Prometheus scrapes are neither counted nor logged
    if request.path == "/prometheus":
        return response

    duration = time.perf_counter() - g.start
    duration_ms = round(duration * 1000)
    status = response.status_code

    with metrics_lock:
        requests_total += 1
        latencies_ms.append(duration_ms)
        if status >= 500:
            errors_5xx_total += 1
        if status == 409:
            conflicts_409_total += 1
    HTTP_REQUESTS.labels(request.method, str(status)).inc()
    HTTP_DURATION.labels(request.method).observe(duration)

    # Docker calls /healthz every 10 seconds; log only when it fails
    if request.path == "/healthz" and status == 200:
        return response

    line = {
        "time": utc(datetime.now(timezone.utc)),
        "level": "error" if status >= 500 else "info",
        "instance": INSTANCE_NAME,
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


@app.errorhandler(psycopg.OperationalError)
def database_unavailable(e):
    g.error = "database unreachable"
    return jsonify({"error": "database unavailable"}), 503


@app.errorhandler(Exception)
def unhandled_exception(e):
    # 404, 405 and other HTTP errors keep Flask's normal response
    if isinstance(e, HTTPException):
        return e
    APP_EXCEPTIONS.labels(type(e).__name__).inc()
    g.error = f"{type(e).__name__}: {e}"
    return jsonify({"error": "internal error"}), 500


# --- Pages ---

@app.get("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


# --- Authentication ---

@app.post("/api/auth/register")
def register():
    body = request.get_json(silent=True) or {}
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    if "@" not in email:
        return jsonify({"error": "a valid email is required"}), 400
    if len(password) < 8:
        return jsonify({"error": "password must be at least 8 characters"}), 400

    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=9)).decode()
    try:
        with connect() as conn:
            user = conn.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id, email",
                (email, password_hash),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        return jsonify({"error": "email already registered"}), 409
    return auth_response(user, 201)


@app.post("/api/auth/login")
def login():
    body = request.get_json(silent=True) or {}
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))

    with connect() as conn:
        user = conn.execute(
            "SELECT id, email, password_hash FROM users WHERE email = %s", (email,)
        ).fetchone()
    # Same message for unknown email and wrong password
    if user is None or not bcrypt.checkpw(password.encode(), user["password_hash"].encode()):
        return jsonify({"error": "invalid email or password"}), 401
    return auth_response(user, 200)


@app.post("/api/auth/logout")
def logout():
    # JWTs are stateless: logging out means the browser deletes its token
    return "", 204


@app.get("/api/auth/me")
def me():
    with connect() as conn:
        user = conn.execute("SELECT id, email FROM users WHERE id = %s", (g.user_id,)).fetchone()
    if user is None:
        return jsonify({"error": "authentication required"}), 401
    return jsonify({"id": str(user["id"]), "email": user["email"]})


# --- Documents (each user sees only their own) ---

@app.get("/api/documents")
def list_documents():
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title, updated_at FROM documents WHERE owner_id = %s ORDER BY updated_at DESC",
            (g.user_id,),
        ).fetchall()
    return jsonify([
        {"id": str(r["id"]), "title": r["title"], "updatedAt": utc(r["updated_at"])}
        for r in rows
    ])


@app.post("/api/documents")
def create_document():
    body = request.get_json(silent=True) or {}
    title = str(body.get("title", "")).strip()
    if not title:
        return jsonify({"error": "title is required"}), 400

    with connect() as conn:
        row = conn.execute(
            "INSERT INTO documents (owner_id, title) VALUES (%s, %s) RETURNING *",
            (g.user_id, title),
        ).fetchone()
    return jsonify(to_json(row)), 201


@app.get("/api/documents/<doc_id>")
def get_document(doc_id):
    if not is_uuid(doc_id):
        return jsonify({"error": "document not found"}), 404

    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = %s AND owner_id = %s", (doc_id, g.user_id)
        ).fetchone()
    # Another user's document looks exactly like a missing one
    if row is None:
        return jsonify({"error": "document not found"}), 404
    return jsonify(to_json(row))


@app.put("/api/documents/<doc_id>")
def update_document(doc_id):
    if not is_uuid(doc_id):
        return jsonify({"error": "document not found"}), 404

    body = request.get_json(silent=True) or {}
    if "content" not in body:
        return jsonify({"error": "content is required"}), 400
    version = body.get("version")
    # bool is a subclass of int in Python, so reject it explicitly
    if not isinstance(version, int) or isinstance(version, bool):
        return jsonify({"error": "version must be an integer"}), 400

    with connect() as conn:
        # Optimistic locking: update only if nobody saved since this version
        row = conn.execute(
            """
            UPDATE documents
            SET content = %s, version = version + 1, updated_at = now()
            WHERE id = %s AND owner_id = %s AND version = %s
            RETURNING *
            """,
            (str(body["content"]), doc_id, g.user_id, version),
        ).fetchone()
        if row is None:
            current = conn.execute(
                "SELECT * FROM documents WHERE id = %s AND owner_id = %s", (doc_id, g.user_id)
            ).fetchone()

    if row is not None:
        doc = to_json(row)
        # Tell every session viewing this document (on any instance)
        socketio.emit("document_updated", doc, to=f"doc:{doc_id}")
        return jsonify(doc)

    if current is None:
        return jsonify({"error": "document not found"}), 404
    return jsonify({
        "error": "document was changed by someone else",
        "current": to_json(current),
    }), 409


# --- Health and metrics ---

@app.get("/healthz")
def healthz():
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
    except psycopg.Error:
        g.error = "database unreachable"
        return jsonify({"status": "unhealthy", "db": "unreachable", "instance": INSTANCE_NAME}), 503
    return jsonify({"status": "healthy", "db": "ok", "instance": INSTANCE_NAME})


@app.get("/metrics")
def metrics():
    with metrics_lock:
        latencies = sorted(latencies_ms)
        data = {
            "instance": INSTANCE_NAME,
            "uptime_seconds": round(time.time() - started_at),
            "requests_total": requests_total,
            "errors_5xx_total": errors_5xx_total,
            "conflicts_409_total": conflicts_409_total,
        }

    def percentile(p):
        if not latencies:
            return 0
        return latencies[min(len(latencies) - 1, int(len(latencies) * p / 100))]

    data["latency_ms"] = {"p50": percentile(50), "p95": percentile(95)}
    return jsonify(data)


@app.get("/prometheus")
def prometheus():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


# --- Real-time (Socket.IO) ---

@socketio.on("connect")
def on_connect(auth):
    user_id = user_from_token((auth or {}).get("token", ""))
    if user_id is None:
        raise ConnectionRefusedError("unauthorized")
    with socket_users_lock:
        socket_users[request.sid] = user_id
    REALTIME_CONNECTIONS.inc()


@socketio.on("disconnect")
def on_disconnect():
    with socket_users_lock:
        removed = socket_users.pop(request.sid, None)
    if removed is not None:
        REALTIME_CONNECTIONS.dec()


@socketio.on("join")
def on_join(data):
    doc_id = (data or {}).get("documentId")
    with socket_users_lock:
        user_id = socket_users.get(request.sid)
    if user_id is None or not is_uuid(doc_id):
        return {"ok": False, "error": "document not found"}

    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM documents WHERE id = %s AND owner_id = %s", (doc_id, user_id)
        ).fetchone()
    if row is None:
        return {"ok": False, "error": "document not found"}

    # Each document has its own room, so broadcasts reach only its viewers
    join_room(f"doc:{doc_id}")
    return {"ok": True}
