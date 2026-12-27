"""NFR2: the API shape is fixed by DTOs and presenters, not by the domain object."""
from dataclasses import fields
from datetime import datetime, timezone

from collabdocs.application.dtos import DocumentDetails, Person, VersionDetails
from collabdocs.application.mappers import document_details
from collabdocs.domain.document import Document
from collabdocs.presenters import document_json, version_details_json

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def test_a_new_domain_attribute_does_not_reach_the_api():
    doc, _ = Document.create("d1", "owner-1", "Notes", NOW)
    before = document_json(document_details(doc, "owner-1"))
    doc.internal_note = "secret"           # a field added to the domain object
    doc._collaborators_cache = ["x"]
    after = document_json(document_details(doc, "owner-1"))
    assert before == after
    assert "internal_note" not in after


def test_document_dto_has_a_fixed_field_set():
    assert [f.name for f in fields(DocumentDetails)] == [
        "id", "title", "content", "version", "created_at", "updated_at", "access"]


def test_presenters_produce_the_phase_4_json_keys():
    d = DocumentDetails("d1", "Notes", "text", 2, NOW, NOW, "owner")
    assert set(document_json(d)) == {"id", "title", "content", "version", "createdAt", "updatedAt", "access"}
    assert "access" not in document_json(DocumentDetails("d1", "Notes", "text", 2, NOW, NOW))
    v = VersionDetails(2, "Notes", "text", Person("u1", "a@example.com"), NOW, None)
    assert set(version_details_json(v)) == {"number", "title", "content", "savedBy", "savedAt", "restoredFrom"}
