import json
import os
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone

import psycopg
from flask import Flask, g, jsonify, request, send_from_directory
from psycopg.rows import dict_row

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
DATABASE_URL = os.environ["DATABASE_URL"]
INSTANCE_NAME = os.environ.get("INSTANCE_NAME", "local")

app = Flask(__name__, static_folder=PUBLIC_DIR, static_url_path="")

# Metrics, kept in memory and shared by all threads of this instance
metrics_lock = threading.Lock()
started_at = time.time()
requests_total = 0
errors_5xx_total = 0
conflicts_409_total = 0
latencies_ms = deque(maxlen=1000)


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
    except ValueError:
        return False


@app.before_request
def start_timer():
    g.start = time.perf_counter()


@app.after_request
def record_request(response):
    global requests_total, errors_5xx_total, conflicts_409_total
    duration_ms = round((time.perf_counter() - g.start) * 1000)
    status = response.status_code

    with metrics_lock:
        requests_total += 1
        latencies_ms.append(duration_ms)
        if status >= 500:
            errors_5xx_total += 1
        if status == 409:
            conflicts_409_total += 1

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


@app.get("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/api/documents")
def list_documents():
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title, updated_at FROM documents ORDER BY updated_at DESC"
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
            "INSERT INTO documents (title) VALUES (%s) RETURNING *", (title,)
        ).fetchone()
    return jsonify(to_json(row)), 201


@app.get("/api/documents/<doc_id>")
def get_document(doc_id):
    if not is_uuid(doc_id):
        return jsonify({"error": "document not found"}), 404

    with connect() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = %s", (doc_id,)).fetchone()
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
            WHERE id = %s AND version = %s
            RETURNING *
            """,
            (str(body["content"]), doc_id, version),
        ).fetchone()
        if row is not None:
            return jsonify(to_json(row))

        current = conn.execute("SELECT * FROM documents WHERE id = %s", (doc_id,)).fetchone()
    if current is None:
        return jsonify({"error": "document not found"}), 404
    return jsonify({
        "error": "document was changed by someone else",
        "current": to_json(current),
    }), 409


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
