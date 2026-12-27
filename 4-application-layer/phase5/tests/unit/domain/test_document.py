"""Document invariants and editing. Plain values only: no fixtures, no Flask, no repositories."""
from datetime import datetime, timezone

import pytest

from collabdocs.domain.document import Document
from collabdocs.domain.errors import InvalidContent, InvalidTitle, VersionConflict
from collabdocs.domain.events import DocumentCreated, DocumentEdited
from collabdocs.domain.version import Version

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


@pytest.mark.parametrize("title", ["", "   ", "x" * 200, None])
def test_invalid_title_cannot_be_constructed(title):
    with pytest.raises(InvalidTitle):
        Document("d1", "owner", title)


def test_title_is_trimmed_and_199_characters_is_fine():
    assert Document("d1", "owner", "  Notes  ").title == "Notes"
    assert len(Document("d1", "owner", "x" * 199).title) == 199


def test_title_messages():
    with pytest.raises(InvalidTitle, match="title is required"):
        Document("d1", "owner", " ")
    with pytest.raises(InvalidTitle, match="shorter than 200"):
        Document("d1", "owner", "x" * 200)


def test_create_gives_version_1_and_an_event():
    doc, first = Document.create("d1", "owner", "Notes", NOW)
    assert (doc.version, doc.content) == (1, "")
    assert first == Version("d1", 1, "Notes", "", "owner", NOW)
    assert doc.pull_events() == [DocumentCreated("d1", "owner", NOW, "Notes")]


def test_edit_increments_version_and_returns_it():
    doc = Document("d1", "owner", "Notes")
    v = doc.edit("owner", "hello", 1, NOW)
    assert (doc.content, doc.version, doc.updated_at) == ("hello", 2, NOW)
    assert v == Version("d1", 2, "Notes", "hello", "owner", NOW)
    assert doc.pull_events() == [DocumentEdited("d1", "owner", NOW, 2)]


def test_edit_with_stale_version_is_a_conflict_and_changes_nothing():
    doc = Document("d1", "owner", "Notes", content="first", version=2)
    with pytest.raises(VersionConflict):
        doc.edit("owner", "stale", 1, NOW)
    assert (doc.content, doc.version) == ("first", 2)
    assert doc.pull_events() == []


def test_edit_without_content_is_invalid():
    with pytest.raises(InvalidContent, match="content is required"):
        Document("d1", "owner", "Notes").edit("owner", None, 1, NOW)


def test_pull_events_clears_them():
    doc, _ = Document.create("d1", "owner", "Notes", NOW)
    assert len(doc.pull_events()) == 1
    assert doc.pull_events() == []
