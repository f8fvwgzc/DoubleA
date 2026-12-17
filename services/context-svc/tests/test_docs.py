"""R77/R78: text extraction, chunking, and the document worker's one-content-once rules (no services)."""

import asyncio
import hashlib
import io
import zipfile

import pytest
from app.docs import extract, worker
from app.graph.writer import Link, Node

LIMITS = {"zip_members": 50, "zip_bytes": 10_000}


def office(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def test_text_markdown_code_and_html():
    assert extract.extract(b"# Title\nbody", "notes.md", None, LIMITS) == "# Title\nbody"
    assert extract.extract("café".encode(), "a.py", "application/octet-stream", LIMITS) == "café"
    html = (
        b"<html><style>x{}</style><body><h1>Hi</h1><p>one</p><script>evil()</script><p>two</p></body></html>"
    )
    assert extract.extract(html, "page.html", None, LIMITS) == "Hi\none\ntwo"
    assert extract.extract(b"plain", "README", None, LIMITS) == "plain"


def test_office_files():
    docx = office({"word/document.xml": f"<w:document {W}><w:body><w:p><w:r><w:t>Hello </w:t></w:r><w:r>"
                   "<w:t>world</w:t></w:r></w:p><w:p><w:r><w:t>Second</w:t></w:r></w:p></w:body></w:document>"})  # fmt: skip
    assert extract.extract(docx, "spec.docx", None, LIMITS) == "Hello world\nSecond"
    pptx = office({"ppt/slides/slide2.xml": f"<p:sld {A} xmlns:p='p'><a:p><a:r><a:t>Two</a:t></a:r></a:p></p:sld>",
                   "ppt/slides/slide1.xml": f"<p:sld {A} xmlns:p='p'><a:p><a:r><a:t>One</a:t></a:r></a:p></p:sld>"})  # fmt: skip
    assert extract.extract(pptx, "deck.pptx", None, LIMITS) == "# Slide 1\nOne\n\n# Slide 2\nTwo"
    xlsx = office({"xl/sharedStrings.xml": f"<sst {S}><si><t>name</t></si><si><t>Ada</t></si></sst>",
                   "xl/worksheets/sheet1.xml": f'<worksheet {S}><sheetData><row><c t="s"><v>0</v></c><c><v>7</v>'
                   '</c></row><row><c t="s"><v>1</v></c><c t="inlineStr"><is><t>x</t></is></c></row></sheetData>'
                   "</worksheet>"})  # fmt: skip
    assert extract.extract(xlsx, "t.xlsx", None, LIMITS) == "# Sheet 1\nname\t7\nAda\tx"


@pytest.mark.parametrize(
    ("data", "name", "why"),
    [
        (b"API_KEY=1", ".env", "secrets"),
        (b"API_KEY=1", ".env.local", "secrets"),
        (b"-----BEGIN", "server.pem", "secrets"),
        (b"x", "id_ed25519", "secrets"),
        (b"\x89PNG\r\n\x1a\n\x00\x00", "logo.png", "unsupported type"),
        (b"abc\x00def", "data.txt", "binary"),
        (b"%PDF-1.4 broken", "a.pdf", "unreadable PDF"),
        (b"not a zip", "a.docx", "not a valid Office file"),
    ],
)
def test_unsupported_and_never_read(data, name, why):
    with pytest.raises(extract.Unsupported, match=why):
        extract.extract(data, name, None, LIMITS)


def test_zip_limits_stop_zip_bombs():
    many = office({f"word/x{n}.xml": "<a/>" for n in range(60)})
    with pytest.raises(extract.Unsupported, match="too many parts"):
        extract.extract(many, "a.docx", None, LIMITS)
    big = office({"word/document.xml": f"<w:document {W}>" + "<w:p/>" * 3000 + "</w:document>"})
    with pytest.raises(extract.Unsupported, match="too large when unpacked"):
        extract.extract(big, "a.docx", None, LIMITS)


def test_chunks_overlap_lines_but_not_long_paragraphs():
    text = "\n".join(f"line {n}" for n in range(1, 131))
    assert [(a, b) for a, b, _ in extract.chunks(text)] == [(1, 60), (51, 110), (101, 130)]
    prose = "\n".join("x" * 1000 for _ in range(10))
    assert [(a, b) for a, b, _ in extract.chunks(prose)] == [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10)]
    assert extract.chunks("") == [] and extract.chunks("y" * 7000)[1][2] == "y" * 3000


def att(n: int, data: bytes, name: str = "a.md") -> dict:
    return {"id": f"att{n}", "sha": hashlib.sha256(data).hexdigest(), "filename": name, "path": None,
            "ct": "text/markdown", "known": False}  # fmt: skip


def test_new_content_becomes_one_document_with_chunks():
    data = b"# Spec\n" + b"\n".join(b"line %d" % n for n in range(100))
    ops, props = worker._ops("w1", att(1, data), data)
    did = worker.doc_id("w1", att(1, data)["sha"])
    assert props["status"] == "ready" and props["chunks"] == 2
    assert ops[0] == Node("Document", did, ops[0].props) and ops[0].props["title"] == "a.md"
    assert Link("HasContent", "att1", did) in ops
    chunks = [o for o in ops if isinstance(o, Node) and o.label == "Chunk"]
    assert [c.id for c in chunks] == [f"{did}#ch0", f"{did}#ch1"] and chunks[0].props["kind"] == "document"


def test_wrong_hash_or_unknown_type_is_recorded_not_retried():
    data = b"hello"
    _, props = worker._ops("w1", att(1, b"other bytes"), data)
    assert props["status"] == "failed" and "sha256" in props["error"]
    ops, props = worker._ops("w1", att(2, data, "photo.heic") | {"ct": "image/heic"}, data)
    assert props["status"] == "unsupported" and len(ops) == 2  # Document + link, no chunks


async def none_removed(ws):
    return 0


def test_run_links_known_content_and_fetches_each_new_content_once(monkeypatch):
    same, other = b"same content", b"other content"
    pending = [att(1, same) | {"known": True}, att(2, other), att(3, other, "copy.md")]
    fetched, written, linked = [], [], []

    async def read(q, **kw):
        return pending

    async def link_known(ws, a):
        linked.append(a["id"])
        return True

    async def fetch(ws, a):
        fetched.append(a["id"])
        return other

    async def run_ops(ops, extra=None):
        written.extend(ops)

    monkeypatch.setattr(worker.db, "read", read)
    monkeypatch.setattr(worker, "_link_known", link_known)
    monkeypatch.setattr(worker, "_fetch", fetch)
    monkeypatch.setattr(worker.writer, "run", run_ops)
    monkeypatch.setattr(worker.embedder, "kick", lambda ws: None)
    monkeypatch.setattr(worker, "_collect", none_removed)
    out = asyncio.run(worker.run("w1"))
    assert out == {"ws": "w1", "linked": 2, "extracted": 1, "unsupported": 0, "failed": 0, "pending": 0,
                   "removed": 0}  # fmt: skip
    assert fetched == ["att2"] and linked == [
        "att1",
        "att3",
    ]  # same bytes under another name: linked, not refetched
    assert sum(isinstance(o, Node) and o.label == "Document" for o in written) == 1


def test_unreachable_store_leaves_the_upload_pending(monkeypatch):
    async def read(q, **kw):
        return [att(1, b"x")]

    async def fetch(ws, a):
        raise worker.Transient("ConnectError")

    async def run_ops(ops, extra=None):
        raise AssertionError("nothing is written for a transient failure")

    monkeypatch.setattr(worker.db, "read", read)
    monkeypatch.setattr(worker, "_fetch", fetch)
    monkeypatch.setattr(worker.writer, "run", run_ops)
    monkeypatch.setattr(worker, "_collect", none_removed)
    assert asyncio.run(worker.run("w1"))["pending"] == 1
