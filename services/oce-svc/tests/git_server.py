"""A git host for tests: bare repositories over http (`git http-backend`), and GitHub's pull requests.

A repository made with a token wants it for reading and writing, like a private one; without one it is
read-only. `requests` holds what came in: (method, path, authorization). `/moved/...` redirects to another
host, `/slow/...` never answers.
"""

import base64
import contextlib
import json
import os
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PASSED = {
    "CONTENT_TYPE": "content-type",
    "HTTP_CONTENT_ENCODING": "content-encoding",
    "HTTP_GIT_PROTOCOL": "git-protocol",
}


def basic(token: str) -> str:
    return "basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()


class GitHost:
    def __init__(self, root: Path):
        self.root, self.tokens = root, {}
        self.requests: list[tuple[str, str, str]] = []
        self.pulls: list[dict] = []
        self.moved_to = ""
        self.closing = threading.Event()
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(root),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Ann",
            "GIT_AUTHOR_EMAIL": "ann@acme.test",
            "GIT_COMMITTER_NAME": "Ann",
            "GIT_COMMITTER_EMAIL": "ann@acme.test",
        }

    def __enter__(self):
        host = self

        class Handler(Request):
            at = host

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.closing.set()
        self.http.shutdown()
        self.http.server_close()

    def git(self, *args: str, cwd: Path | None = None, stdin: bytes | None = None) -> str:
        p = subprocess.run(
            ["git", *args], cwd=cwd or self.root, env=self.env, input=stdin, capture_output=True, check=False
        )
        assert p.returncode == 0, f"git {args}: {p.stderr.decode(errors='replace')}"
        return p.stdout.decode(errors="surrogateescape")

    def repo(self, name: str, files: dict[str, str | bytes], token: str | None = None) -> str:
        """A new repository with `files` on main → its URL."""
        work, bare = self.root / "work" / name, self.root / "bare" / f"{name}.git"
        work.mkdir(parents=True)
        self.git("init", "-q", "-b", "main", cwd=work)
        for path, text in files.items():
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_bytes(text if isinstance(text, bytes) else text.encode())
        self.git("add", "-A", cwd=work)
        self.git("commit", "-q", "-m", "first", cwd=work)
        self.git("clone", "-q", "--bare", str(work), str(bare))
        self.tokens[f"/{name}.git"] = token
        return f"{self.base}/{name}.git"

    def review(self, name: str, branch: str, files: dict[str, str | None], update: bool = False) -> None:
        """Somebody pushes a commit to the branch (None: the file goes); `update`: merges main first, like GitHub's
        "Update branch"."""
        work = self.root / "review" / uuid.uuid4().hex
        self.git("clone", "-q", "-b", branch, str(self.root / "bare" / f"{name}.git"), str(work))
        if update:
            self.git("merge", "-q", "--no-edit", "origin/main", cwd=work)
        for path, text in files.items():
            (work / path).unlink() if text is None else (work / path).write_text(text)
        self.git("add", "-A", cwd=work)
        if files:
            self.git("commit", "-q", "-m", "review", cwd=work)
        self.git("push", "-q", "origin", branch, cwd=work)

    def show(self, name: str, what: str) -> str:
        """`main:a.txt`, or the files of a branch."""
        bare = self.root / "bare" / f"{name}.git"
        return (
            self.git("show", what, cwd=bare)
            if ":" in what
            else self.git("ls-tree", "-r", "--name-only", what, cwd=bare)
        )

    def branches(self, name: str) -> list[str]:
        return self.git(
            "for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=self.root / "bare" / f"{name}.git"
        ).split()


class Request(BaseHTTPRequestHandler):
    at: GitHost

    def log_message(self, *_):
        pass

    def body(self) -> bytes:
        if "chunked" not in self.headers.get("transfer-encoding", ""):
            return self.rfile.read(int(self.headers.get("content-length") or 0))
        out = b""
        while size := int(self.rfile.readline().split(b";")[0], 16):
            out += self.rfile.read(size)
            self.rfile.readline()
        self.rfile.readline()
        return out

    def answer(self, status: int, body: bytes = b"", **headers: str) -> None:
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        with contextlib.suppress(ConnectionError):
            self.serve()

    do_POST = do_GET

    def serve(self) -> None:
        u, auth, data = urlsplit(self.path), self.headers.get("authorization", ""), self.body()
        self.at.requests.append((self.command, u.path, auth))
        if u.path.startswith("/moved/"):
            return self.answer(302, location=self.at.moved_to + self.path.removeprefix("/moved"))
        if u.path.startswith("/slow/"):
            self.at.closing.wait(30)
            return None
        if u.path.startswith("/api/"):
            return self.pull_requests(u, auth, data)
        name = u.path[: u.path.find(".git") + 4]
        if name not in self.at.tokens:
            return self.answer(404)
        token, writes = self.at.tokens[name], "git-receive-pack" in self.path
        if token and auth.lower() != basic(token).lower() or writes and not token:
            return self.answer(401, www_authenticate='Basic realm="git"')
        return self.backend(u, data, "agent" if token else "")

    def backend(self, u, data: bytes, user: str) -> None:
        env = self.at.env | {
            "GIT_PROJECT_ROOT": str(self.at.root / "bare"),
            "GIT_HTTP_EXPORT_ALL": "1",
            "PATH_INFO": u.path,
            "QUERY_STRING": u.query,
            "REQUEST_METHOD": self.command,
            "REMOTE_USER": user,
            "REMOTE_ADDR": "127.0.0.1",
            "CONTENT_LENGTH": str(len(data)),
        }
        env |= {k: self.headers[h] for k, h in PASSED.items() if h in self.headers}
        out = subprocess.run(
            ["git", "http-backend"], env=env, input=data, capture_output=True, check=False
        ).stdout
        head, _, body = out.partition(b"\r\n\r\n")
        fields = dict(line.split(": ", 1) for line in head.decode().split("\r\n") if ": " in line)
        self.answer(int(fields.pop("Status", "200").split()[0]), body, **fields)

    def pull_requests(self, u, auth: str, data: bytes) -> None:
        """POST: a new one, 422 when the branch has one. GET: the open ones of a branch."""
        repo, pulls = u.path.removeprefix("/api/repos/").removesuffix("/pulls"), self.at.pulls
        if auth != f"Bearer {self.at.tokens.get(f'/{repo}.git')}":
            return self.answer(401, b'{"message": "Bad credentials"}')
        if self.command == "GET":
            head = parse_qs(u.query)["head"][0].partition(":")[2]
            return self.answer(
                200, json.dumps([p for p in pulls if p["head"] == head and p["repo"] == repo]).encode()
            )
        new = json.loads(data) | {"repo": repo}
        if any(p["head"] == new["head"] and p["repo"] == repo for p in pulls):
            return self.answer(422, b'{"message": "A pull request already exists"}')
        pulls.append(new | {"html_url": f"{self.at.base}/{repo}/pull/{len(pulls) + 1}"})
        return self.answer(201, json.dumps(pulls[-1]).encode())
