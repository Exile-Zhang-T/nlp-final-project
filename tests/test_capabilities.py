import pytest
from agentevo import build_scenario, ScriptedChannel
from agentevo.capabilities import prepare_change, apply_change
from agentevo.goals import ClarificationRequired


def proposal(action="create", name="analyst"):
    return dict(action=action, agent=name, reason="Need data analysis",
                skill="analysis", procedure="Read inputs, compute statistics, check totals, write results.")


@pytest.mark.parametrize("answer", ["no", "", "perhaps"])
def test_denial_has_no_mutation(tmp_path, answer):
    with build_scenario(tmp_path / "run", human=ScriptedChannel([answer])) as s:
        with pytest.raises(ClarificationRequired):
            apply_change(s, proposal())
        assert "analyst" not in s.agents
        assert "analyst" not in {m.name for m in s.team.roster()}


def test_no_human_and_exhausted_script_are_not_approval(tmp_path):
    for i, channel in enumerate([None, ScriptedChannel([])]):
        with build_scenario(tmp_path / str(i), human=channel) as s:
            with pytest.raises(ClarificationRequired):
                apply_change(s, proposal())
            assert "analyst" not in s.agents


def test_approved_member_has_isolated_runtime(tmp_path):
    with build_scenario(tmp_path / "run", human=ScriptedChannel(["yes"])) as s:
        apply_change(s, proposal())
        a, b = s.agents["analyst"], s.agents["engineer"]
        assert a.llm is not b.llm
        assert a.workspace.root != b.workspace.root
        assert a.memory is not b.memory
        assert s.room.has("analyst")
        assert "analyst" in s.evolver.evolvers
        assert s.memories["analyst"].skills()[0].name == "analysis"
        assert "compute statistics" in a.system_note
        assert not a.allow_network and not a.allow_git_push


def test_existing_skill_change_requires_consent(tmp_path):
    channel = ScriptedChannel(["no", "yes"])
    with build_scenario(tmp_path / "run", human=channel) as s:
        initial = s.agents["engineer"].system_note
        with pytest.raises(ClarificationRequired):
            apply_change(s, proposal("add_skill", "engineer"))
        assert s.agents["engineer"].system_note == initial
        apply_change(s, proposal("add_skill", "engineer"))
        assert len(s.memories["engineer"].skills()) == 1


def test_invalid_proposal_and_limits_checked_before_asking(tmp_path):
    channel = ScriptedChannel(["yes"])
    with build_scenario(tmp_path / "run", human=channel, max_members=4) as s:
        with pytest.raises(ValueError):
            prepare_change(s, proposal())
        with pytest.raises(ValueError):
            prepare_change(s, {**proposal(), "allow_network": True})
        assert not channel.asked


def test_goal_planner_can_create_and_execute_approved_member(tmp_path):
    import json
    from agentevo import ScriptedLLM, RuleLLM
    def respond(messages):
        if messages[-1].content.startswith("Tool "):
            return '{"final":"done"}'
        data = json.loads(messages[1].content.split("\n", 1)[1])
        return json.dumps({"tool": "write_file", "args": {
            "path": next(iter(data["output_files"].values())), "content": "analysis result"}})
    plan = {"team_change": proposal(), "tasks": [{"id": "analysis", "assignee": "analyst",
        "description": "Analyze data", "assignment_reason": "New approved procedure",
        "outputs": ["result.md"], "acceptance": ["Has analysis"], "depends_on": []}]}
    review = json.dumps({"passed": True, "detail": "checked"})
    with build_scenario(tmp_path / "run", human=ScriptedChannel(["yes"]),
            lead_llm=ScriptedLLM([json.dumps(plan), review, review]),
            llm_factory=lambda name: RuleLLM(respond)) as s:
        assert s.run_goal("Analyze data").outcome == "success"


def test_model_factory_failure_does_not_register_member(tmp_path):
    from agentevo import RuleLLM
    def factory(name):
        if name == "analyst":
            raise RuntimeError("cannot provision model")
        return RuleLLM(lambda _: '{"final":"done"}')
    with build_scenario(tmp_path / "run", human=ScriptedChannel(["yes"]), llm_factory=factory) as s:
        with pytest.raises(RuntimeError):
            apply_change(s, proposal())
        assert "analyst" not in {m.name for m in s.team.roster()}
