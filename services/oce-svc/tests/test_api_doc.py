"""docs/OCE-API.md is what other projects build on: whatever it names must be in the code, and the other way round."""

import json
import re
from pathlib import Path
from typing import get_args

import pytest
import yaml
from app.config import Settings
from app.control import bootstrap, errors, schemas, schemas_proactive
from app.control.router import create
from app.features.notices import EVENTS
from app.models.control import GROUP_DONE, GROUP_LIVE, TASK_DONE, TASK_LIVE, TASK_WAITING
from app.utils.spaces import LIMITS
from scripts.api_doc import DOC, anchors, calls, put_in, render

from scripts import api_doc

SVC = Path(__file__).resolve().parents[1]
REPO = SVC.parents[1]
TEXT = DOC.read_text()
GUIDE = TEXT.split(api_doc.START)[0]


def source(*folders: Path, kinds: tuple[str, ...] = (".py",)) -> str:
    return "\n".join(p.read_text() for f in folders for p in sorted(f.rglob("*")) if p.suffix in kinds)


def section(name: str) -> str:
    """The text under a heading, up to the next one of the same or a higher level."""
    level, rest = re.search(rf"^(#+) {re.escape(name)}\n(.*)", GUIDE, re.M | re.S).groups()
    return re.split(rf"^#{{1,{len(level)}}} ", rest, maxsplit=1, flags=re.M)[0]


def named(text: str) -> set[str]:
    return set(re.findall(r"`([^`\n]+)`", text))


def test_the_reference_is_what_the_code_says():
    assert put_in(TEXT, render()) == TEXT, "run `make oce-api-doc`"


def test_every_example_payload_is_accepted():
    used = set()
    for route, method in calls(create().openapi()):
        name = f"{method} {route.path.replace(':path}', '}')}"
        if route.body_field:
            _, wrong = route.body_field.validate(api_doc.EXAMPLES[name], {}, loc=("body",))
            assert not wrong, f"{name}: {wrong}"
            used.add(name)
    assert used == set(api_doc.EXAMPLES), "an example for a call that does not exist"


def test_the_example_bootstrap_files_are_valid():
    written = yaml.safe_load(
        re.search(r"```yaml\n(version: 1.*?)```", GUIDE, re.S)
        .group(1)
        .replace("${SLACK_BOT_TOKEN}", "xoxb-123456789")
    )
    for doc in (written, yaml.safe_load((SVC / "manifests/base/bootstrap.yaml").read_text())):
        assert set(doc) <= {"version", "clients", "namespaces"}
        for c in doc.get("clients", []):
            schemas.ClientIn.model_validate({k: v for k, v in c.items() if k != "key"})
        for n in doc["namespaces"]:
            schemas.NamespaceIn.model_validate({k: v for k, v in n.items() if k not in bootstrap.KINDS})
            for kind, (model, _) in bootstrap.KINDS.items():
                for item in n.get(kind, []):
                    model.model_validate({k: v for k, v in item.items() if k != "key"})


def test_every_error_code_is_explained():
    code = set(re.findall(r'ApiError\(\s*[0-9a-z_.]+, "([a-z_]+)"', source(SVC / "app/control")))
    code |= {c for _, c in errors.RPC.values()} | {"approval_required"}
    told = {
        c
        for row in section("Errors").splitlines()
        if re.match(r"\| \d", row)
        for c in named(row.split("|")[2])
    }
    assert code - told == set()
    everything = source(SVC / "app")
    assert [c for c in told if f'"{c}"' not in everything] == []


def test_every_setting_exists():
    known = {"NON_AGENTIC"}  # read by libs/common
    for name, f in Settings.model_fields.items():
        known |= {name.upper(), *([f.alias] if f.alias else []), *getattr(f.validation_alias, "choices", [])}
    told = {
        n
        for row in section("Settings").splitlines()
        if row.startswith("| `")
        for n in named(row.split("|")[1])
    }
    assert told - known == set()
    may_set = set(re.findall(r'"([A-Z_]+)"', re.search(r"SETTINGS = \((.*?)\)", (REPO / "scripts/oce_k8s/memory.py").read_text(), re.S).group(1)))  # fmt: skip
    rows = [row for row in section("Settings").splitlines() if row.startswith("| `") and "⚙" in row]
    marked = {n for row in rows for n in named(row.split("|")[1])}
    assert may_set <= marked | {"AUTHZ_URL", "AUTHZ_ON_ERROR", "SANDBOX_PULL_SECRET"}


def test_every_input_of_the_installer_is_explained():
    used = set(re.findall(r'(?:env|need)\("([A-Z_]+)"', source(REPO / "scripts/oce_k8s")))
    told = named(section("Deploy")) | set(
        re.findall(r"\b([A-Z][A-Z_]+)=", section("Deploy"))
    )  # `A=b` and ini blocks
    assert used - told - {"OCE_K8S_FILE"} == set()
    commands = set(re.findall(r"make oce-k8s CMD=([a-z]+)`", section("Deploy")))
    assert commands == {"up", "upgrade", "check", "key", "ca", "render"}


def test_the_one_computer_commands_are_the_scripts_own():
    told = set(re.findall(r"CMD=([a-z]+)", section("One computer")))
    script = (REPO / "scripts/oce-one.sh").read_text()
    have = {c for line in re.findall(r"^  ([a-z |]+)\)", script, re.M) for c in line.split(" | ")}
    assert told == have


def test_what_channels_can_hear_is_explained():
    told = {
        n
        for row in section("Channels").splitlines()
        if row.startswith("| `")
        for n in named(row.split("|")[1])
    }
    assert set(EVENTS) == {n for n in told if "." in n}
    assert set(EVENTS) == set(get_args(schemas_proactive.Event))


def test_states_limits_and_events_are_the_codes_own():
    tasks = section("Tasks")
    assert {*TASK_WAITING, *TASK_LIVE, *TASK_DONE, *GROUP_LIVE, *GROUP_DONE} <= named(tasks)
    assert set(LIMITS) <= named(section("Limits"))
    code = source(SVC / "app")
    told = {
        e for row in section("Events").splitlines() if row.startswith("| `") for e in named(row.split("|")[1])
    }
    sent = set(re.findall(r'(?:emit|say)\(\s*(?:[^"]{0,40},\s*)?"([a-z_]+(?:\.[a-z_]+)?)"', code))
    sent |= set(re.findall(r'\("((?:group|task|tasks)\.[a-z_]+)", (?:\{|what|keys|by)', code)) | {
        "tool.result",
        "task.finished",
    }
    sent |= {
        f"group.{state}" for state in ("paused", "running", "canceling")
    }  # control_group: f"group.{new}"
    assert sent - {"agent.proposed"} == told  # that one is DoubleA's


@pytest.mark.parametrize("place", ["the document", "the code"])
def test_links_lead_somewhere(place: str):
    if place == "the document":
        found = re.findall(r"\]\(#([a-z0-9-]+)\)", TEXT)
    else:
        kinds = (".py", ".yaml", ".properties", ".md", ".sh")
        found = re.findall(r"OCE-API\.md#([a-z0-9-]+)", source(SVC / "app", SVC / "manifests", SVC / "docs",
                                                             REPO / "scripts", REPO / "specs", kinds=kinds))  # fmt: skip
    assert found and set(found) - anchors(TEXT) == set()


def test_the_json_in_the_document_is_json():
    for block in re.findall(r"```json\n(.*?)```", TEXT, re.S):
        json.loads(block)
