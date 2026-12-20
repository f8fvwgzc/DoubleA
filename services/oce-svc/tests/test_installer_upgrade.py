"""An upgrade of OpenClaw Enterprise that fails (R91, scripts/oce_k8s): the good dump stays, and an old version never
starts on a database that a newer one may have changed."""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

A, B, C = "a" * 40, "b" * 40, "c" * 40
GOOD = f"occ-of-{A[:12]}.dump"
NOTES = {"applied": "x", "running": A, "revision": A, "channel": "latest", "controller": A, "runtime": A}
DONE, WAITING = {"terminated": {"exitCode": 0}}, {"waiting": {}}
MODULES = (
    "checks",
    "cluster",
    "console",
    "control_plane",
    "database",
    "keys",
    "kube",
    "memory",
    "release",
    "service",
)


class Cluster:
    """What control_plane.install asks of a cluster; the backup's script runs for real in `root`."""

    context = "test"

    def __init__(self, parts, root: Path, notes: dict):
        self.parts, self.root, self.notes = parts, root, dict(notes)
        self.state: str | None = "deployed" if notes else None
        self.job, self.migration, self.scaled, self.helm_run = "job-a", DONE, [], None
        self.db = root / "db"
        self.db.write_text("good")
        (root / "bin").mkdir()
        dump = root / "bin/pg_dump"
        dump.write_text(
            f'#!/bin/sh\nwhile [ $# -gt 1 ]; do [ "$1" = -f ] && out=$2; shift; done\ncp "{self.db}" "$out"\n'
        )
        dump.chmod(0o755)

    def ctl(self, *args, **_) -> str:
        if args[0] == "scale":
            self.scaled.append(args[3])
        if args[0] == "exec":
            script = args[-1].replace("/var/lib/postgresql", str(self.root))
            subprocess.run(["sh", "-c", script], check=True, env={"PATH": f"{self.root}/bin:/usr/bin:/bin"})
        return ""

    def get(self, what, *args):
        if what == "job":
            return {"metadata": {"uid": self.job}, "status": {}}
        if any(a.endswith(f"controller-uid={self.job}") for a in args):
            return {
                "items": [
                    {"status": {"initContainerStatuses": [{"name": "migration", "state": self.migration}]}}
                ]
            }
        return {"items": []}

    def helm(self, *_, **__) -> None:
        self.state = "deployed" if self.helm_run() else "failed"
        if self.state == "failed":
            raise self.parts["kube"].Stop("helm upgrade failed")

    def release(self, *_):
        return self.state

    def secret(self, *_):
        return {"secret": "x"}

    def why(self, *_):
        return ""

    def nothing(self, *_, **__):
        return {}

    keep_secret = put_secret = rollout = nothing

    def change(self, to: str, good=False, job=None, migration=DONE, db=None, upgrade=True) -> str:
        """`upgrade` (or `up`) finds release `to`; Helm starts `job`, whose migrations leave the database as `db`."""

        def run():
            self.job, self.migration = (job, migration) if job else (self.job, self.migration)
            self.db.write_text(db or self.db.read_text())
            return good

        self.scaled, self.helm_run = [], run
        self.parts["release"].resolve = lambda channel: {
            "channel": channel,
            "revision": to,
            "controller": to,
            "runtime": to,
        }
        try:
            self.parts["control_plane"].install(self, upgrade)
        except SystemExit as e:
            return str(e)
        return "ok"

    def dumps(self) -> dict[str, str]:
        return {f.name: f.read_text() for f in (self.root / "backup").glob("*")}


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    folder = Path(__file__).parents[3] / "scripts/oce_k8s"
    if not folder.is_dir():
        pytest.skip("only in the whole repository")
    monkeypatch.syspath_prepend(str(folder))
    monkeypatch.delenv("OCE_DATA", raising=False)
    parts = {n: importlib.import_module(n) for n in MODULES}
    cp = parts["control_plane"]
    monkeypatch.setattr(cp, "remembered", lambda k: dict(k.notes))
    monkeypatch.setattr(cp, "remember", lambda k, **more: k.notes.update(more))
    monkeypatch.setattr(cp, "network", lambda _: (["192.0.2.1/32"], ["192.0.2.2/32"], 6443))
    for name in ("installation", "values"):
        monkeypatch.setattr(cp, name, lambda *_: {})
    monkeypatch.setattr(parts["cluster"], "pod_cidrs", lambda _: ["10.0.0.0/16"])
    monkeypatch.setattr(parts["release"], "chart", lambda _: "chart")
    monkeypatch.setattr(parts["release"], "resolve", None)
    yield lambda notes: Cluster(parts, tmp_path, notes)
    for n in MODULES:
        sys.modules.pop(n, None)


def test_the_good_dump_stays_until_an_upgrade_has_ended_well(cluster):
    k = cluster(NOTES)
    assert "stay stopped" in k.change(B, job="job-b", db="half changed") and k.scaled == ["--replicas=0"]
    assert k.dumps() == {GOOD: "good"}
    # there is a newer release by now, and this time its Pod does not even start: the old version must stay away
    assert "stay stopped" in k.change(C, job="job-c", migration=WAITING) and k.scaled == ["--replicas=0"]
    assert k.dumps() == {GOOD: "good", f"{GOOD}.later": "half changed"}
    assert k.change(C, good=True, job="job-d", db="changed", upgrade=False) == "ok"
    assert k.scaled == ["--replicas=0", "--replicas=1"] and k.dumps()[GOOD] == "good"
    assert (k.notes["running"], k.notes["touched"], k.notes["started"]) == (C, "", "yes")
    assert k.change(B, good=True, job="job-e") == "ok" and k.dumps() == {f"occ-of-{C[:12]}.dump": "changed"}


def test_a_chart_that_helm_refuses_changes_nothing(cluster):
    """The Job of the version before, which did migrate, is still there."""
    k = cluster(NOTES)
    assert "the version before runs again" in k.change(B) and k.scaled == ["--replicas=0", "--replicas=1"]
    k.db.write_text("good, a week later")
    assert k.change(B, good=True, job="job-b") == "ok" and k.dumps() == {GOOD: "good, a week later"}


def test_a_failed_change_does_not_make_it_a_new_installation(cluster):
    k = cluster(NOTES)
    k.change(B)
    assert k.notes["applied"] == "" and k.parts["memory"].installed(k.notes)
    assert k.change(B, good=True, job="job-b", upgrade=False) == "ok"


def test_a_first_start(cluster):
    k = cluster({})
    assert k.change(A, good=True, job="job-1") == "ok" and k.scaled == [] and k.dumps() == {}
    assert k.notes["started"] == "yes"
