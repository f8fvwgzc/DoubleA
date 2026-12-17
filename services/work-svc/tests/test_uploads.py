"""R77/R78: upload paths, and search showing a Document once with only the uploads the caller may read."""

import uuid
from types import SimpleNamespace

import pytest
from app.features.files import clean_path
from app.features.search import _documents
from fastapi import HTTPException


def test_folder_paths_are_cleaned_and_names_kept():
    assert clean_path(None, "report.pdf") == ("report.pdf", None)
    assert clean_path(None, "C:\\Users\\me\\report.pdf") == ("report.pdf", None)
    assert clean_path("docs/./api//spec.md", "spec.md") == ("spec.md", "docs/api/spec.md")
    assert clean_path("  ", None) == ("file", None)


@pytest.mark.parametrize("bad", ["../etc/passwd", "docs/../../x", "a/" * 260 + "b"])
def test_paths_that_leave_the_folder_are_refused(bad):
    with pytest.raises(HTTPException) as e:
        clean_path(bad, "x")
    assert e.value.status_code == 422


def a(name, issue, path=None):
    return SimpleNamespace(id=uuid.uuid4(), filename=name, path=path, issue_id=issue, task_id=None)


def test_a_document_shows_once_with_only_readable_uploads():
    mine, secret = uuid.uuid4(), uuid.uuid4()
    a1, a2, a3 = a("spec.md", mine), a("spec-copy.md", mine, "v2/spec-copy.md"), a("salaries.md", secret)
    att = {str(x.id): x for x in (a1, a2, a3)}
    hits = [
        {"kind": "Document", "id": "d1", "title": "spec.md\nv2/spec-copy.md\nsalaries.md",
         "attachments": [{"id": str(x.id)} for x in (a1, a2, a3)]},
        {"kind": "Document", "id": "d2", "title": "salaries.md", "attachments": [{"id": str(a3.id)}]},
        {"kind": "Issue", "id": str(mine), "title": "x"},
    ]  # fmt: skip
    assert _documents(hits, att, {mine}) == {"d1"}
    d1 = hits[0]
    assert d1["title"] == "spec.md (+1 more names)"  # the name from the unreadable issue is gone
    assert [x["filename"] for x in d1["attachments"]] == ["spec.md", "spec-copy.md"]
    assert hits[1]["attachments"] == []
