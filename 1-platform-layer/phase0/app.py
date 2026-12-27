import json
import os
import uuid
from datetime import datetime, timezone

from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
DOCS_DIR = os.path.join(BASE_DIR, "data", "documents")

os.makedirs(DOCS_DIR, exist_ok=True)

app = Flask(__name__, static_folder=PUBLIC_DIR, static_url_path="")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def doc_path(doc_id):
    return os.path.join(DOCS_DIR, doc_id + ".json")


@app.get("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/api/documents")
def list_documents():
    docs = []
    for name in os.listdir(DOCS_DIR):
        if name.endswith(".json"):
            with open(os.path.join(DOCS_DIR, name), encoding="utf-8") as f:
                doc = json.load(f)
            docs.append({"id": doc["id"], "title": doc["title"], "updatedAt": doc["updatedAt"]})
    docs.sort(key=lambda d: d["updatedAt"], reverse=True)
    return jsonify(docs)


@app.post("/api/documents")
def create_document():
    body = request.get_json(silent=True) or {}
    title = str(body.get("title", "")).strip()
    if not title:
        return jsonify({"error": "title is required"}), 400

    timestamp = now()
    doc = {
        "id": str(uuid.uuid4()),
        "title": title,
        "content": "",
        "createdAt": timestamp,
        "updatedAt": timestamp,
    }
    with open(doc_path(doc["id"]), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return jsonify(doc), 201


@app.get("/api/documents/<doc_id>")
def get_document(doc_id):
    # The id is used as a file name, so only accept real UUIDs
    try:
        uuid.UUID(doc_id)
    except ValueError:
        return jsonify({"error": "document not found"}), 404
    if not os.path.exists(doc_path(doc_id)):
        return jsonify({"error": "document not found"}), 404

    with open(doc_path(doc_id), encoding="utf-8") as f:
        return jsonify(json.load(f))


@app.put("/api/documents/<doc_id>")
def update_document(doc_id):
    try:
        uuid.UUID(doc_id)
    except ValueError:
        return jsonify({"error": "document not found"}), 404
    if not os.path.exists(doc_path(doc_id)):
        return jsonify({"error": "document not found"}), 404

    body = request.get_json(silent=True) or {}
    if "content" not in body:
        return jsonify({"error": "content is required"}), 400

    with open(doc_path(doc_id), encoding="utf-8") as f:
        doc = json.load(f)
    doc["content"] = str(body["content"])
    doc["updatedAt"] = now()
    with open(doc_path(doc_id), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return jsonify(doc)


if __name__ == "__main__":
    app.run(port=5000)
