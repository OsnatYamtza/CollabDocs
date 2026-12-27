import json

from datetime import datetime, timezone

import pytest

from collabdocs.application.dtos import DocumentDetails

from collabdocs.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationError,
)
from collabdocs.presenters import document_json
from conftest import register

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def log_lines(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]


def test_every_response_has_a_unique_request_id(client):
    first = client.get("/metrics").headers["X-Request-ID"]
    second = client.get("/metrics").headers["X-Request-ID"]
    assert first and second and first != second


def test_every_response_has_a_response_time(client):
    value = client.get("/metrics").headers["X-Response-Time"]
    assert value.endswith("ms") and value[:-2].isdigit()


def test_error_responses_also_have_the_headers(client):
    response = client.get("/api/documents")
    assert response.status_code == 401
    assert "X-Request-ID" in response.headers
    assert "X-Response-Time" in response.headers


def test_missing_token_returns_401(client):
    response = client.get("/api/documents")
    assert response.status_code == 401
    body = response.get_json()
    assert (body["error"], body["code"]) == ("authentication required", "unauthenticated")
    assert body["requestId"] == response.headers["X-Request-ID"]


def test_invalid_token_returns_401(client):
    response = client.get("/api/documents", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401


@pytest.mark.parametrize("error, status, body", [
    (ValidationError("title is required"), 400, {"error": "title is required", "code": "invalid_input"}),
    (AuthenticationError("authentication required"), 401,
     {"error": "authentication required", "code": "unauthenticated"}),
    (NotFoundError("document not found"), 404, {"error": "document not found", "code": "not_found"}),
    (ConflictError("email already registered"), 409, {"error": "email already registered", "code": "conflict"}),
    (ServiceUnavailableError(), 503, {"error": "database unavailable", "code": "unavailable"}),
])
def test_typed_errors_are_mapped_once(app, error, status, body):
    @app.get("/raise")
    def raise_error():
        raise error

    response = app.test_client().get("/raise")
    assert response.status_code == status
    # Phase 5 envelope: the request ID is added to every error body
    assert response.get_json() == {**body, "requestId": response.headers["X-Request-ID"]}


def test_details_carry_validation_fields_and_the_conflict_document(app):
    current = DocumentDetails("1", "Notes", "text", 3, NOW, NOW)

    @app.get("/invalid")
    def invalid():
        raise ValidationError("version must be an integer", fields={"version": "version must be an integer"})

    @app.get("/conflict")
    def conflict():
        raise ConflictError("changed", current=current)

    client = app.test_client()
    assert client.get("/invalid").get_json()["details"] == {"fields": {"version": "version must be an integer"}}
    body = client.get("/conflict").get_json()
    assert body["code"] == "conflict"
    assert body["details"]["current"] == document_json(current)


def test_unexpected_exception_returns_500_and_is_logged(app, capsys):
    @app.get("/boom")
    def boom():
        raise RuntimeError("something broke")

    response = app.test_client().get("/boom")
    assert response.status_code == 500
    body = response.get_json()
    assert (body["error"], body["code"]) == ("internal error", "internal")
    line = log_lines(capsys)[-1]
    assert line["level"] == "error"
    assert line["error"] == "RuntimeError: something broke"


def test_flask_404_and_405_pass_through(client):
    assert client.get("/no-such-route").status_code == 404
    assert client.delete("/healthz").status_code == 405


def test_one_structured_log_line_per_request(client, capsys):
    headers = register(client)
    capsys.readouterr()
    response = client.post("/api/documents", json={"title": "Notes"}, headers=headers)

    # Phase 5: creating a document also writes an audit line; count request lines only
    lines = [line for line in log_lines(capsys) if line.get("type") != "audit"]
    assert len(lines) == 1
    line = lines[0]
    assert line["request_id"] == response.headers["X-Request-ID"]
    assert line["user_id"] is not None
    assert line["method"] == "POST"
    assert line["path"] == "/api/documents"
    assert line["status"] == 201
    assert line["level"] == "info"
    assert isinstance(line["duration_ms"], int)


def test_log_user_is_null_without_a_token(client, capsys):
    client.get("/api/documents")
    assert log_lines(capsys)[-1]["user_id"] is None


def test_healthy_healthz_and_prometheus_are_not_logged(client, capsys):
    client.get("/healthz")
    client.get("/prometheus")
    assert log_lines(capsys) == []
