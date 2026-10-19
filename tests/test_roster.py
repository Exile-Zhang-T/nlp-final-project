"""The team-size axis has to vary exactly one thing.

Comparing "a team" with "a single agent" is only meaningful if the single
agent can do everything the team can. Otherwise a difference measures which
skills were available, not how many agents there were -- two variables moved
together, and no result can separate them.
"""

from __future__ import annotations

import pytest

from agentevo.scenario import ALL_SKILLS, DEFAULT_TEAMMATES, roster_for_size


@pytest.mark.parametrize("size", [1, 2, 3, 4, 8])
def test_every_roster_size_covers_every_skill(size: int) -> None:
    roster = roster_for_size(size)
    assert len(roster) == size
    covered = {skill for _, skills in roster for skill in skills}
    assert covered == set(ALL_SKILLS)


def test_the_single_agent_baseline_is_capable_not_handicapped() -> None:
    """A solo agent that lacks a skill cannot be a baseline for a team.

    The first version of this idea would have given the solo agent one skill
    group and let the router fall back to it, which passes every task into an
    agent that was never told it could use half the tools. The result would
    have looked like "teams are better" for a reason that has nothing to do
    with teams.
    """
    (name, skills), = roster_for_size(1)
    assert set(skills) == set(ALL_SKILLS)
    assert name == "agent1"


def test_the_default_roster_is_a_different_thing_on_purpose() -> None:
    """The shipped roster has overlapping-but-different skills, for the demo.

    Keeping these separate is the point: a demo wants specialists, a controlled
    comparison wants identical capability. Conflating them is how a topology
    experiment accidentally measures specialisation instead.
    """
    default = {tuple(sorted(skills)) for _, skills in DEFAULT_TEAMMATES}
    assert len(default) > 1, "the default roster is meant to be heterogeneous"
    assert len(DEFAULT_TEAMMATES) == 3


def test_a_team_of_zero_is_refused() -> None:
    with pytest.raises(ValueError):
        roster_for_size(0)
