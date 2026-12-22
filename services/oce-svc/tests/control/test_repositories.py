"""Code tasks on a repository adapter, end to end with a local git host (tests/git_server.py)."""

import json
import shutil
import uuid

import pytest

from ..git_server import GitHost, basic
from .conftest import task

TOKEN = "repo-token-" + "7" * 24


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    with GitHost(tmp_path_factory.mktemp("git")) as h:
        yield h


def connect(
    service, host, files: dict, token: str | None = TOKEN, want: int = 200, **more
) -> tuple[str, str]:
    """A namespace with an agent and the repository `shop` → (namespace, its name at the host)."""
    ns, name = service.space(), f"acme/shop-{uuid.uuid4().hex[:8]}"
    service.agent(ns)
    body = {
        "url": host.repo(name, files, token),
        "api_url": f"{host.base}/api",
        **({"token": token} if token else {}),
    }
    service.call("PUT", f"/namespaces/{ns}/repositories/shop", body | more, want)
    return ns, name


def code(key: str, steps: str, **more) -> dict:
    return task(key, steps, repository="shop", **more)


def one(service, ns: str, group: dict, key: str) -> dict:
    return service.call("GET", f"/namespaces/{ns}/task-groups/{group['id']}/tasks/{key}")


def folder(service, branch: str):
    """The work folder of the task with this branch."""
    runs = service.tmp / "runs/threads"
    return next(
        p.parents[2] for p in runs.glob("*/*/repo/.git/HEAD") if p.read_text().strip().endswith(branch)
    )


def test_work_is_pushed_as_branches_with_pull_requests(service, host):
    ns, name = connect(service, host, {"app.py": "1\n"})
    g = service.group(ns, [
        code("api", "RUN: cat app.py > api.txt\nANSWER: the api is done"),
        code("web", "RUN: echo web > web.txt"),
        code("look", "RUN: ls", depends_on=["api"]),
        code("join", "RUN: ls; echo j > join.txt", depends_on=["look", "web"], review="person"),
    ])  # fmt: skip
    seen = service.ended(ns, g)
    by = {t["key"]: t for t in seen["tasks"]}
    assert by["join"]["status"] == "in_review", by
    assert by["join"]["output"].split() == [
        "api.txt",
        "app.py",
        "web.txt",
    ], "also the work behind a task that only looked"
    branch = {k: t["result"]["git"].get("branch") for k, t in by.items()}
    assert branch["api"] == f"agent/coder/{g['id'].replace('-', '')[-8:]}-api" and branch["look"] is None
    assert set(host.branches(name)) == {"main", branch["api"], branch["web"], branch["join"]}
    assert host.show(name, branch["api"]).split() == ["api.txt", "app.py"] and host.show(
        name, "main"
    ).split() == ["app.py"]
    pulls = {p["head"]: p for p in host.pulls if p["repo"] == name}
    assert pulls.keys() == set(host.branches(name)) - {"main"} and {p["base"] for p in pulls.values()} == {
        "main"
    }
    assert pulls[branch["api"]]["title"] == "api" and "the api is done" in pulls[branch["api"]]["body"]
    assert by["api"]["result"]["pull_request"] == pulls[branch["api"]]["html_url"]

    # sent back: the same folder, branch and pull request
    at = f"/namespaces/{ns}/task-groups/{g['id']}/tasks/join/review"
    service.call("POST", at, {"decision": "rework", "feedback": "RUN: echo more >> join.txt"})
    seen = service.ended(ns, g)
    join = one(service, ns, g, "join")
    assert (join["status"], join["attempt"]) == ("in_review", 2), join
    mine = [p for p in host.pulls if p["head"] == join["result"]["git"]["branch"]]
    assert len(mine) == 1 and join["result"]["pull_request"] == mine[0]["html_url"]
    assert host.show(name, f"{mine[0]['head']}:join.txt") == "j\nmore\n"
    service.call("POST", at, {"decision": "approve"})
    assert service.ended(ns, g)["status"] == "succeeded"

    # the token went to the host alone
    runs = [service.call("GET", f"/namespaces/{ns}/runs/{t['run_id']}") for t in seen["tasks"]]
    for hidden in (TOKEN, basic(TOKEN).split()[1]):
        assert hidden not in json.dumps([seen, join, runs]) + (service.tmp / "svc.log").read_text()
        files = [p for p in (service.tmp / "runs").rglob("*") if p.is_file()]
        assert files and all(hidden.encode() not in p.read_bytes() for p in files)


def test_a_reviewers_commit_reaches_the_rework_and_the_next_task(service, host):
    ns, name = connect(service, host, {"app.py": "1\n"})
    g = service.group(ns, [
        code("api", "RUN: echo a > api.txt", review="person", max_attempts=1),
        code("web", "RUN: ls", depends_on=["api"]),
    ])  # fmt: skip
    branch = next(t for t in service.ended(ns, g)["tasks"] if t["key"] == "api")["result"]["git"]["branch"]
    at = f"/namespaces/{ns}/task-groups/{g['id']}/tasks/api/review"
    host.review(name, branch, {"fix1.txt": "1\n"})
    service.call("POST", at, {"decision": "rework", "feedback": "RUN: ls; echo more >> api.txt"})
    service.ended(ns, g)
    api = one(service, ns, g, "api")
    assert api["status"] == "in_review" and "fix1.txt" in api["output"], api
    host.review(name, branch, {"fix2.txt": "2\n"})
    service.call("POST", at, {"decision": "approve"})
    done = service.ended(ns, g)
    assert done["status"] == "succeeded", done
    assert one(service, ns, g, "web")["output"].split() == ["api.txt", "app.py", "fix1.txt", "fix2.txt"]


def test_a_conflict_is_solved_by_the_task_that_joins(service, host):
    ns, name = connect(service, host, {"same.txt": "start\n"}, pull_requests=False)
    g = service.group(
        ns,
        [
            code("left", "RUN: echo left > same.txt"),
            code("right", "RUN: echo right > same.txt"),
            code(
                "join",
                "RUN: grep -c -e '<<<<<<<' -e '>>>>>>>' same.txt; echo both > same.txt",
                depends_on=["left", "right"],
            ),
        ],
    )
    done = service.ended(ns, g)
    join = next(t for t in done["tasks"] if t["key"] == "join")
    assert done["status"] == "succeeded" and join["output"].strip() == "2", done
    assert host.show(name, f"{join['result']['git']['branch']}:same.txt") == "both\n"
    assert join["result"]["git"]["pushed"] and "pull_request" not in join["result"]
    assert not any(p["repo"] == name for p in host.pulls)


def test_without_a_token_the_result_is_a_patch(service, host):
    ns, name = connect(service, host, {"app.py": "print(1)\n"}, token=None)
    g = service.group(
        ns,
        [code("fix", "RUN: echo 'print(2)' > app.py"), code("next", "RUN: cat app.py", depends_on=["fix"])],
    )
    done = service.ended(ns, g)
    assert done["status"] == "succeeded" and done["tasks"][1]["output"].strip() == "print(2)", done
    assert "patch" not in done["tasks"][0]["result"], "a list of tasks stays small"
    fix = one(service, ns, g, "fix")
    onto = host.root / "work" / name
    host.git("am", "-q", cwd=onto, stdin=fix["result"]["patch"].encode())
    assert (onto / "app.py").read_text() == "print(2)\n"
    assert fix["result"]["git"]["pushed"] is False and host.branches(name) == ["main"]
    assert one(service, ns, g, "next")["result"]["git"] == {"changed": False, "pushed": False}


def test_a_patch_is_what_the_agent_wrote(service, host):
    text = "Basic responsibilities of this team\\nraise Error(token authentication_required)\\n"
    ns, name = connect(service, host, {"app.py": "1\n"}, token=None)
    g = service.group(ns, [code("docs", f"RUN: printf '{text}' > README.md")])
    assert service.ended(ns, g)["status"] == "succeeded"
    onto = host.root / "work" / name
    host.git("am", "-q", cwd=onto, stdin=one(service, ns, g, "docs")["result"]["patch"].encode())
    assert (onto / "README.md").read_text() == text.replace("\\n", "\n")


def test_a_repository_that_refuses_fails_the_task_with_the_reason(service, host):
    ns, name = connect(service, host, {"a": "1"}, api_url=f"{host.base}/none")
    at = f"/namespaces/{ns}/repositories/"
    good = service.call("GET", at + "shop")
    service.call(
        "PUT", at + "locked", {"url": good["url"], "token": "wrong-token-" + "1" * 20, "pull_requests": False}
    )
    service.call(
        "PUT",
        at + "old",
        {"url": good["url"], "token": TOKEN, "pull_requests": False, "default_branch": "develop"},
    )
    g = service.group(ns, [
        task("locked", "RUN: ls", repository="locked"), task("branch", "RUN: ls", repository="old"),
        code("pr", "RUN: echo x > x.txt"), code("after", "RUN: ls", depends_on=["pr"]),
    ])  # fmt: skip
    done = service.ended(ns, g)
    by = {t["key"]: t for t in done["tasks"]}
    assert done["status"] == "failed" and [by[k]["status"] for k in by] == [
        "failed",
        "failed",
        "failed",
        "skipped",
    ]
    assert "git fetch failed" in by["locked"]["error"] and "develop" in by["branch"]["error"]
    assert "GitHub PR failed (404)" in by["pr"]["error"]
    assert "wrong-token" not in json.dumps(done) and TOKEN not in json.dumps(done)

    # the API address is corrected (same host: the stored token stays): the retry only opens the pull request
    service.call("PUT", at + "shop", {"url": good["url"], "api_url": f"{host.base}/api"})
    service.call(
        "POST", f"/namespaces/{ns}/task-groups/{g['id']}/tasks/pr/retry", {"feedback": "ANSWER: again"}
    )
    assert service.ended(ns, g)["tasks"][3]["status"] == "succeeded", "what was skipped runs now"
    pr = one(service, ns, g, "pr")
    assert pr["status"] == "succeeded" and [p["html_url"] for p in host.pulls if p["repo"] == name] == [
        pr["result"]["pull_request"]
    ]


def test_later_tasks_build_on_work_whose_folder_was_cleaned_up(service, host):
    for token in (TOKEN, None):
        ns, _ = connect(service, host, {"app.py": "1\n"}, token=token, pull_requests=False)
        g = service.group(ns, [code("first", "RUN: echo 1 > first.txt")])
        assert service.ended(ns, g)["status"] == "succeeded"
        branch = one(service, ns, g, "first")["result"]["git"]["branch"]
        shutil.rmtree(folder(service, branch))
        more = {"tasks": [code("second", "RUN: ls", depends_on=["first"])]}
        at = f"/namespaces/{ns}/task-groups/{g['id']}/tasks"
        if not token:  # nobody has it any more: said at once, and the group stays as it is
            error = service.call("POST", at, more, 409)["error"]
            assert error["details"] == {"tasks": ["first"]} and "create a new task group" in error["message"]
            assert service.ended(ns, g)["status"] == "succeeded"
            continue
        service.call("POST", at, more, 201)
        second = service.ended(ns, g)["tasks"][1]
        assert second["status"] == "succeeded" and second["output"].split() == ["app.py", "first.txt"], second


def test_the_adapter_keeps_its_token(service, host):
    ns, _ = connect(service, host, {"a": "1"})
    at = f"/namespaces/{ns}/repositories/shop"
    got = service.call("GET", at)
    assert got["secret_set"] is True and got["default_branch"] == "main" and got["pull_requests"] is True
    listed = service.call("GET", f"/namespaces/{ns}/repositories")
    assert [r["key"] for r in listed["items"]] == ["shop"] and TOKEN not in json.dumps([got, listed])
    same = {"url": got["url"], "api_url": got["api_url"]}
    assert service.call("PUT", at, same)["secret_set"] is True, "not sent: the stored one stays"
    moved = "http://127.0.0.1:1"
    for body in (same | {"url": f"{moved}/acme/shop"}, same | {"api_url": f"{moved}/api"}):
        error = service.call("PUT", at, body, 422)["error"]
        assert "again" in error["message"], "a stored token never goes to a new address"
    assert service.call("GET", at)["url"] == got["url"]
    for url in (
        "http://10.0.0.1/a/b",
        "file:///etc/x/y",
        f"{host.base}/only-one",
        f"{host.base}/a/../b",
        f"{host.base}/a/b?x=1",
    ):
        service.call("PUT", at, {"url": url, "token": TOKEN}, 422)
    for bad in ("--upload-pack=x", "a..b", "x.lock"):
        service.call("PUT", at, same | {"default_branch": bad}, 422)


def test_a_repository_in_use_is_not_deleted(service, host):
    ns, _ = connect(service, host, {"a": "1"}, pull_requests=False)
    at = f"/namespaces/{ns}/repositories/shop"
    g = service.group(ns, [code("wait", "RUN: ls", review="person")])
    service.ended(ns, g)
    error = service.call("DELETE", at, want=409)["error"]
    assert error["details"]["task_group"] == g["id"], error
    unknown = {"name": "Work", "tasks": [task("look", "RUN: ls", repository="nope")]}
    assert "nope" in service.call("POST", f"/namespaces/{ns}/task-groups", unknown, 422)["error"]["message"]
    other = service.space()
    service.agent(other)
    theirs = {"name": "Work", "tasks": [code("look", "RUN: ls")]}
    error = service.call("POST", f"/namespaces/{other}/task-groups", theirs, 422)["error"]
    assert "unknown repositories: shop" in error["message"], "another namespace's repository is not there"
    service.call("POST", f"/namespaces/{ns}/task-groups/{g['id']}/tasks/wait/review", {"decision": "approve"})
    assert service.ended(ns, g)["status"] == "succeeded"
    service.call("DELETE", at, want=204)
    service.call("GET", at, want=404)
