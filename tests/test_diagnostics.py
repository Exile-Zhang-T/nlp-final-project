import json
import pytest
from agentevo import ScriptedLLM, build_scenario
from agentevo import diagnostics as diag
from test_goals import task, fake_workers, verdict


def logs(base):
    path = next((base / 'diagnostics').glob('*/diagnostics.jsonl'))
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


def test_invalid_final_review_keeps_original_and_traceback(tmp_path):
    raw = '{"passed":"true","detail":"looks good"}'
    model = ScriptedLLM([json.dumps({'tasks':[task('a')]}), verdict(), raw])
    with build_scenario(tmp_path/'run', lead_llm=model) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal('work', max_replans=0)
        assert result.outcome == 'needs_attention'
    rows = logs(tmp_path/'run')
    assert any(r.get('raw') == raw and r['kind']=='model_response' for r in rows)
    error = next(r for r in rows if r.get('stage')=='review')
    assert error['exception_type']=='MalformedResponse'
    assert 'boolean' in error['message']
    assert 'Traceback' in error['traceback']
    assert any(r.get('task_id')=='a' for r in rows)
    assert len({r['run_id'] for r in rows}) == 1


def test_planning_failure_survives_before_goal_directory(tmp_path):
    with build_scenario(tmp_path/'run', lead_llm=ScriptedLLM(['bad']*3)) as scenario:
        with pytest.raises(ValueError):
            scenario.run_goal('work')
    rows = logs(tmp_path/'run')
    assert sum(r['kind']=='model_response' for r in rows)==3
    assert any(r.get('stage')=='run_goal' and r.get('traceback') for r in rows)


def test_credentials_redacted_without_dropping_evidence(tmp_path):
    logger = diag.Diagnostics(tmp_path/'logs')
    logger.write('test', api_key='private', raw='Bearer secret sk-example123 evidence')
    raw=(tmp_path/'logs/diagnostics.jsonl').read_text()
    assert 'private' not in raw and 'sk-example123' not in raw and 'Bearer secret' not in raw
    assert 'evidence' in raw
