"""R27: work-svc events become typed ops (no database needed)."""

from app.graph import mapping, refs
from app.graph.writer import Append, Delete, Link, Next, Node, Unlink, UnlinkId, Via, statements

WS, ACTOR = "ws-1", "u-actor"


def ev(entity, action, id, data=None, changes=None, sync_id=7):
    return {"sync_id": sync_id, "ws": WS, "actor": ACTOR, "at": "2026-12-16T10:00:00Z", "entity": entity,
            "id": id, "action": action, "changes": changes or {}, "data": data}  # fmt: skip


ISSUE = {"id": "i-1", "team_id": "t-1", "project_id": "p-1", "milestone_id": None, "iteration_id": None,
         "number": 8, "identifier": "ENG-8", "title": "Cedar policy", "description": "see ENG-2 and `decide()`",
         "status": "InProgress", "priority": 2, "estimate": 3, "assignee_id": "u-2", "creator_id": "u-1",
         "labels": [{"id": "l-1", "workspace_id": WS, "team_id": None, "name": "Bug", "color": "#f00"}],
         "task_count": 0}  # fmt: skip


def by(ops, kind):
    return [o for o in ops if isinstance(o, kind)]


def test_issue_update_maps_nodes_edges_activity_and_refs():
    ops, texts = mapping.ops_for(
        ev("issue", "updated", "i-1", ISSUE, {"status": "InProgress"}), {"status": "Ready"}
    )
    nodes = {(n.label, n.id) for n in by(ops, Node)}
    assert {("Issue", "i-1"), ("Label", "l-1"), ("Activity", "act:7")} <= nodes
    issue = next(n for n in by(ops, Node) if n.label == "Issue")
    assert issue.props["ws"] == WS and issue.props["priority"] == 2 and "task_count" not in issue.props
    via = {(v.edge, tuple(v.dsts)) for v in by(ops, Via)}
    assert ("IssueOf", ("t-1",)) in via and ("AssignedTo", ("u-2",)) in via
    assert ("IssueInMilestone", ()) in via  # null field clears the edge
    assert ("HasLabel", ("l-1",)) in via
    acts = {a.edge: a for a in by(ops, Append)}
    assert set(acts) == {"UpdatedIssue", "ChangedStatus"}
    assert (
        acts["ChangedStatus"].props["from"] == "Ready" and acts["ChangedStatus"].props["to"] == "InProgress"
    )
    assert by(ops, Next) and texts == [("Issue", "i-1", WS, "Cedar policy\nsee ENG-2 and `decide()`")]
    assert {lk.edge for lk in by(ops, Link)} == {"ActivityOnIssue"}


def test_member_event_makes_role_edges_and_removes_old_roles():
    data = {"user": {"id": "u-9", "name": "Mina", "email": "m@x", "kind": "human"}, "role": "member"}
    ops, _ = mapping.ops_for(ev("member", "updated", "u-9", data, {"role": "member"}))
    assert ("User", "u-9") in {(n.label, n.id) for n in by(ops, Node)}
    links = {lk.edge: lk for lk in by(ops, Link)}
    assert links["MemberOfWorkspace"].props == {"role": "member"}
    assert {u.edge for u in by(ops, Unlink)} == {"AdministersWorkspace", "GuestOfWorkspace"}
    assert {a.edge for a in by(ops, Append)} == {"ManagedMembers", "ChangedMembership"}
    assert {"ActivityOnUser", "ActivityOnWorkspace"} <= set(links)


def test_relation_created_and_deleted():
    data = {"id": "r-1", "issue_id": "i-1", "related_issue_id": "i-2", "type": "blocks"}
    ops, _ = mapping.ops_for(ev("relation", "created", "r-1", data))
    blocks = [lk for lk in by(ops, Link) if lk.edge == "Blocks"]
    assert blocks and blocks[0].link_id == "relation:r-1"
    assert {a.edge for a in by(ops, Append)} == {"Linked"}
    ops, _ = mapping.ops_for(ev("relation", "deleted", "r-1"))
    assert {u.edge for u in by(ops, UnlinkId)} == {"Blocks", "RelatesTo", "DuplicateOf"}


def test_delete_and_backfill_upsert():
    ops, _ = mapping.ops_for(ev("issue", "deleted", "i-1"))
    assert by(ops, Delete) == [Delete("Issue", "i-1")] and not by(ops, Append)
    ops, _ = mapping.ops_for(ev("issue", "upsert", "i-1", ISSUE, sync_id=0))
    assert not any(n.label == "Activity" for n in by(ops, Node))


def test_writer_groups_and_last_via_wins():
    ops = [Via("AssignedTo", "i-1", ["u-1"]), Via("AssignedTo", "i-1", ["u-2"]), Node("Issue", "i-1", {})]
    stmts = statements(ops)
    assert stmts[0][0].startswith("UNWIND $rows AS r MERGE (n:Issue")
    assert stmts[1][1]["rows"] == [{"k": "i-1", "ids": ["u-2"]}]


def test_refs_extraction():
    found = refs.extract("ENG-12 blocks @coder; see app/main.py and `ingest()` in 3f9c2ab")
    assert found["Issue"] == ["ENG-12"] and found["User"] == ["coder"]
    assert found["File"] == ["app/main.py"] and "ingest" in found["Symbol"] and found["Commit"] == ["3f9c2ab"]


def test_team_member_removal_unlinks_only_that_member():
    data = {"user": {"id": "u-9", "name": "Mina", "kind": "human"}, "role": "owner"}
    ops, _ = mapping.ops_for(ev("team_member", "updated", "t-1", data, {"member": "u-9", "role": "owner"}))
    links = {lk.edge: lk for lk in by(ops, Link)}
    assert links["MemberOfTeam"].link_id == "team_member:u-9->t-1"  # not shared by the whole team
    assert (links["OwnsTeam"].src, links["OwnsTeam"].dst) == ("u-9", "t-1")
    # work-svc's delete: entity_id = the team, changes.user_id = who left, no data
    ops, _ = mapping.ops_for(ev("team_member", "deleted", "t-1", None, {"user_id": "u-9"}))
    assert {(u.edge, u.src, u.dst) for u in by(ops, Unlink)} == {
        ("MemberOfTeam", "u-9", "t-1"),
        ("OwnsTeam", "u-9", "t-1"),
    }
    assert not by(ops, UnlinkId) and not by(ops, Delete)


def test_member_removal_unlinks_one_workspace_only():
    ops, _ = mapping.ops_for(ev("member", "deleted", "u-9"))
    assert ("MemberOfWorkspace", "u-9", WS) in {(u.edge, u.src, u.dst) for u in by(ops, Unlink)}
    assert not by(ops, UnlinkId)


def test_alternative_paths_take_the_first_that_is_set():
    e = ev("team_member", "deleted", "t-1", None, {"member": "u-3"})
    assert mapping.resolve(e, "data.user.id|changes.user_id|changes.member") == "u-3"
    assert mapping.resolve(e, "data.user.id|changes.user_id") is None


REPO = {"id": "r-1", "workspace_id": WS, "team_id": "t-1", "project_ids": ["p-2", "p-1"], "provider": "github",
        "full_name": "acme/api", "installation_id": 42, "default_branch": None, "local_path": None,
        "status": "pending", "status_detail": None, "head_sha": None, "indexed_at": None, "created_by": "u-1",
        "created_at": "2026-12-17T10:00:00Z"}  # fmt: skip


def test_repository_links_to_every_project_it_serves():  # R76
    ops, _ = mapping.ops_for(ev("repository", "created", "r-1", REPO))
    node = next(n for n in by(ops, Node) if n.label == "Repository")
    assert node.props["full_name"] == "acme/api" and node.props["ws"] == WS
    assert "project_ids" not in node.props and "installation_id" not in node.props
    via = {v.edge: tuple(v.dsts) for v in by(ops, Via)}
    assert via["RepositoryOfProject"] == ("p-2", "p-1")
    assert via["RepositoryOf"] == (WS,) and via["RepositoryOfTeam"] == ("t-1",)
    unlinked = ev("repository", "updated", "r-1", {**REPO, "project_ids": []}, {"project_unlinked": "p-1"})
    ops, _ = mapping.ops_for(unlinked)
    assert ("RepositoryOfProject", ()) in {
        (v.edge, tuple(v.dsts)) for v in by(ops, Via)
    }  # [] clears the links
    older = {k: v for k, v in REPO.items() if k != "project_ids"}  # a payload from before R76
    ops, _ = mapping.ops_for(ev("repository", "updated", "r-1", older, {"status": "ready"}))
    assert "RepositoryOfProject" not in {v.edge for v in by(ops, Via)}  # no key: links left as they are
