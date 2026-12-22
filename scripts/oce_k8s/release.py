"""Which OpenClaw Enterprise runs: its published images of one commit, and the chart of the same commit."""

import io
import json
import re
import tarfile
import time
import urllib.request
from pathlib import Path

from kube import ROOT, Stop, run, say

REPO = "https://github.com/openclaw/openclaw-enterprise.git"
IMAGES = {
    "controller": "openclaw/openclaw-enterprise-controller",
    "runtime": "openclaw/openclaw-enterprise-runtime",
}
CHART, EXAMPLE = "deploy/helm/openclaw-enterprise", "deploy/examples/production/installation.yaml"
# The commit this installer was tested with. `latest` changes every day, and with it what OCE's installation may say.
TESTED = "sha-433db8334ceb6f1c23b4d0ababe67899fcb76112"  # 2026-12-22
ACCEPT = ", ".join(["application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"])  # fmt: skip


def _read(url: str, token: str = "") -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"accept": ACCEPT})
    if token:
        req.add_unredirected_header("authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read(), r.headers.get("docker-content-digest") or ""


def _image(repo: str, tag: str) -> tuple[str, str]:
    """(immutable reference, the commit it was built from), read from the registry without pulling."""
    token = json.loads(_read(f"https://ghcr.io/token?service=ghcr.io&scope=repository:{repo}:pull")[0])[
        "token"
    ]
    base = f"https://ghcr.io/v2/{repo}"
    raw, digest = _read(f"{base}/manifests/{tag}", token)
    man = json.loads(raw)
    if "manifests" in man:
        first = next(m for m in man["manifests"] if (m.get("platform") or {}).get("os") == "linux")
        man = json.loads(_read(f"{base}/manifests/{first['digest']}", token)[0])
    conf = json.loads(_read(f"{base}/blobs/{man['config']['digest']}", token)[0])
    revision = ((conf.get("config") or {}).get("Labels") or {}).get("org.opencontainers.image.revision", "")
    if not digest.startswith("sha256:") or len(revision) != 40:
        raise Stop(f"ghcr.io/{repo}:{tag} has no digest or no revision label")
    return f"ghcr.io/{repo}@{digest}", revision


def resolve(channel: str) -> dict[str, str]:
    """The two tags of a channel do not move together, so wait until both name the same commit."""
    for _ in range(10):
        got = {k: _image(repo, channel) for k, repo in IMAGES.items()}
        if len({rev for _, rev in got.values()}) == 1:
            return {"channel": channel, "revision": got["controller"][1]} | {
                k: ref for k, (ref, _) in got.items()
            }
        say("  the channel is just being published (two revisions): asking again")
        time.sleep(30)
    raise Stop(f"the images of channel {channel} are from different commits: try again later")


def chart(revision: str) -> Path:
    """The chart of that commit. It is not published as an installable artifact, so it comes from the source."""
    into = ROOT / ".data/oce/charts" / revision[:12]
    if (into / CHART / "Chart.yaml").exists() and (into / EXAMPLE).exists():
        return into / CHART
    src = ROOT / ".data/oce/src"
    if not (src / ".git").exists():
        src = ROOT / ".data/oce/charts/repo"
        if not (src / ".git").exists():
            src.mkdir(parents=True, exist_ok=True)
            run(["git", "init", "-q"], cwd=src)
            run(["git", "remote", "add", "origin", REPO], cwd=src)
    if not run(["git", "rev-parse", "-q", "--verify", f"{revision}^{{commit}}"], cwd=src, check=False):
        run(["git", "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", revision], cwd=src)
    into.mkdir(parents=True, exist_ok=True)
    tar = into / "chart.tar"
    run(["git", "archive", "-o", str(tar), revision, CHART, EXAMPLE], cwd=src)
    with tarfile.open(fileobj=io.BytesIO(tar.read_bytes())) as t:
        t.extractall(into, filter="data")
    tar.unlink()
    return into / CHART


def plugin_catalog(revision: str) -> str:
    """The Codex plugin catalog that this commit knows, as OCE's own production example names it."""
    text = (chart(revision).parents[2] / EXAMPLE).read_text()
    found = re.search(r"^\s*catalogSource:\s*([a-z-]+)", text, re.M)
    return found.group(1) if found else "hosted"
