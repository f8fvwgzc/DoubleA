"""Team members (R83): a team always keeps at least one owner."""

from app.features.teams import orphans
from app.models import TeamRole


def test_a_team_always_keeps_an_owner():
    own, mem = TeamRole.owner, TeamRole.member
    assert orphans(1, own, None) and orphans(1, own, mem)  # remove or demote the last owner
    assert not orphans(2, own, None) and not orphans(2, own, mem)  # another owner stays
    assert not orphans(1, mem, None) and not orphans(1, own, own) and not orphans(1, None, own)
