"""Text out of an uploaded file (R77), by extension first, then content type. Pure functions, no I/O.

Text-like files are decoded; HTML loses its tags; PDF goes through pypdf; DOCX / PPTX / XLSX are zip files
whose XML holds the text (member count and unpacked size are capped against zip bombs). Anything else, and
files that usually hold secrets (.env, keys, certificates), is `Unsupported`: its name stays searchable.
"""

import io
import re
import zipfile
from html.parser import HTMLParser
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET

lazy import pypdf

TEXT = {
    ".txt", ".md", ".markdown", ".rst", ".adoc", ".log", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".xml", ".sql", ".graphql", ".proto", ".tf", ".hcl", ".py", ".pyi", ".js",
    ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".c", ".h", ".cc",
    ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift", ".m", ".r", ".lua", ".pl", ".ex", ".exs", ".erl", ".hs",
    ".sh", ".bash", ".zsh", ".ps1", ".bat", ".vue", ".svelte", ".css", ".scss", ".less", ".dockerfile", ".gradle",
    ".properties", ".diff", ".patch", ".tex", ".bib", ".srt", ".vtt",
}  # fmt: skip
HTML = {".html", ".htm", ".xhtml"}
SECRETS = re.compile(
    r"(^\.env(\..*)?$|\.(pem|key|p12|pfx|jks|keystore|kdbx|crt|cer|der)$|^id_(rsa|dsa|ecdsa|ed25519)$)"
)
NAMES = {"dockerfile", "makefile", "readme", "license", "changelog", "procfile", "gemfile", "justfile"}


class Unsupported(Exception):
    """Not a format we read (or deliberately not read); the reason is shown in the graph."""


def extract(data: bytes, filename: str, content_type: str | None, limits: dict) -> str:
    name = PurePosixPath(filename).name.lower()
    ext = PurePosixPath(name).suffix
    if SECRETS.search(name):
        raise Unsupported("not read: may hold secrets")
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ext == ".pdf" or ctype == "application/pdf":
        return _pdf(data)
    if ext in (".docx", ".pptx", ".xlsx"):
        return {".docx": _docx, ".pptx": _pptx, ".xlsx": _xlsx}[ext](_zip(data, limits))
    if ext in HTML or ctype in ("text/html", "application/xhtml+xml"):
        return _html(_decode(data))
    if (
        ext in TEXT
        or name in NAMES
        or ctype.startswith("text/")
        or ctype in ("application/json", "application/xml")
    ):
        return _decode(data)
    raise Unsupported(f"unsupported type ({ext or ctype or 'unknown'})")


def _decode(data: bytes) -> str:
    if b"\x00" in data[:8192] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise Unsupported("binary content")
    for enc in ("utf-8-sig", "utf-16") if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig",):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "article",
        "pre",
        "table",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in self.SKIP
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        self.skip -= tag in self.SKIP and self.skip > 0

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def _html(text: str) -> str:
    p = _Text()
    p.feed(text)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(p.out)).strip()


def _pdf(data: bytes) -> str:
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Unsupported("encrypted PDF")
        return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()
    except Unsupported:
        raise
    except Exception as e:  # noqa: BLE001  (a broken PDF is a document we cannot read, not a crash)
        raise Unsupported(f"unreadable PDF ({type(e).__name__})") from e


def _zip(data: bytes, limits: dict) -> dict[str, bytes]:
    """The XML members of an Office file, with member count and total unpacked size capped."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise Unsupported("not a valid Office file") from e
    infos = z.infolist()
    if len(infos) > int(limits.get("zip_members") or 2000):
        raise Unsupported("too many parts")
    budget, out = int(limits.get("zip_bytes") or 50 * 2**20), {}
    for i in infos:
        if not i.filename.endswith(".xml"):
            continue
        with z.open(i) as f:
            raw = f.read(budget + 1)  # the header's size can lie: read at most what is left of the budget
        budget -= len(raw)
        if budget < 0:
            raise Unsupported("too large when unpacked")
        out[i.filename] = raw
    return out


def _texts(xml: bytes, para: str, run: str, sep: str = "\n") -> str:
    """Text of every `para` element (its `run` children joined), one per line. Namespaces ignored."""
    root, lines = ET.fromstring(xml), []
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] == para:
            t = "".join(x.text or "" for x in el.iter() if x.tag.rsplit("}", 1)[-1] == run)
            if t.strip():
                lines.append(t)
    return sep.join(lines)


def _docx(parts: dict[str, bytes]) -> str:
    if "word/document.xml" not in parts:
        raise Unsupported("not a Word document")
    return _texts(parts["word/document.xml"], "p", "t")


def _num(name: str) -> int:
    m = re.search(r"(\d+)\.xml$", name)
    return int(m.group(1)) if m else 0


def _pptx(parts: dict[str, bytes]) -> str:
    slides = sorted((n for n in parts if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=_num)
    if not slides:
        raise Unsupported("not a PowerPoint file")
    return "\n\n".join(f"# Slide {_num(n)}\n{_texts(parts[n], 'p', 't')}" for n in slides)


def _xlsx(parts: dict[str, bytes]) -> str:
    sheets = sorted((n for n in parts if re.match(r"xl/worksheets/sheet\d+\.xml$", n)), key=_num)
    if not sheets:
        raise Unsupported("not an Excel file")
    shared: list[str] = []
    if "xl/sharedStrings.xml" in parts:
        for si in ET.fromstring(parts["xl/sharedStrings.xml"]):
            shared.append("".join(x.text or "" for x in si.iter() if x.tag.rsplit("}", 1)[-1] == "t"))
    out = []
    for n in sheets:
        rows = []
        for row in ET.fromstring(parts[n]).iter():
            if row.tag.rsplit("}", 1)[-1] != "row":
                continue
            cells = []
            for c in row:
                kind, val = c.get("t"), None
                for x in c.iter():
                    tag = x.tag.rsplit("}", 1)[-1]
                    if tag == "v" or (tag == "t" and kind == "inlineStr"):
                        val = x.text
                if kind == "s" and val is not None and val.isdigit() and int(val) < len(shared):
                    val = shared[int(val)]
                cells.append(val or "")
            if any(cells):
                rows.append("\t".join(cells))
        out.append(f"# Sheet {_num(n)}\n" + "\n".join(rows))
    return "\n\n".join(out)


def chunks(
    text: str, lines: int = 60, overlap: int = 10, max_chars: int = 3000
) -> list[tuple[int, int, str]]:
    """(start line, end line, text) windows: up to `lines` lines or `max_chars` characters, overlapping by up
    to `overlap` lines and a fifth of `max_chars` (long PDF paragraphs do not repeat whole). A line longer than
    `max_chars` is cut into pieces of that size."""
    rows: list[tuple[int, str]] = []
    for n, line in enumerate(text.splitlines(), 1):
        rows += [(n, line[i : i + max_chars]) for i in range(0, max(len(line), 1), max_chars)]
    out, start = [], 0
    while start < len(rows):
        end, size = start, 0
        while (
            end < len(rows)
            and end - start < lines
            and (size + len(rows[end][1]) <= max_chars or end == start)
        ):
            size += len(rows[end][1]) + 1
            end += 1
        body = "\n".join(r[1] for r in rows[start:end]).strip()
        if body:
            out.append((rows[start][0], rows[end - 1][0], body))
        if end >= len(rows):
            break
        back, kept = 0, 0
        while (
            back < overlap
            and end - 1 - back > start
            and kept + len(rows[end - 1 - back][1]) <= max_chars // 5
        ):
            kept += len(rows[end - 1 - back][1]) + 1
            back += 1
        start = end - back
    return out
