import hashlib
from pathlib import Path
import pytest
from agentevo.project import assemble, publish
from agentevo.sandbox import SubprocessSandbox
from agentevo.errors import MalformedResponse
import sys

class LocalRunner(SubprocessSandbox):
    def __enter__(self): return self
    def __exit__(self,*args): pass

def inputs():
    code={'a':'def classify(): return "positive"','b':'from classifier import classify; assert classify() == "positive"'}
    catalog={k:dict(content=v,sha256=hashlib.sha256(v.encode()).hexdigest(),task_id=k) for k,v in code.items()}
    proposal=dict(action='assemble_project',files=[dict(artifact_id='a',destination='classifier.py'),dict(artifact_id='b',destination='check.py')],checks=[dict(purpose='cross-module integration',argv=[sys.executable,'check.py'])],run_instructions='python check.py')
    return proposal,catalog

def test_cross_file_project_and_clean_publication(tmp_path):
    proposal,catalog=inputs()
    result,files=assemble(tmp_path,proposal,catalog,LocalRunner)
    assert result['passed']
    output=publish(tmp_path,files,result)
    assert sorted(p.name for p in output.iterdir())==['check.py','classifier.py']
    assert (tmp_path/'output/RUN.md').exists()

def test_individually_valid_files_can_fail_integration(tmp_path):
    proposal,catalog=inputs();proposal['files'][0]['destination']='wrong_name.py'
    result,_=assemble(tmp_path,proposal,catalog,LocalRunner)
    assert not result['passed']
    assert 'ModuleNotFoundError' in result['execution'][0]['stderr']
    assert not (tmp_path/'output').exists()

@pytest.mark.parametrize('destination',['../escape.py','/absolute.py','C:/file.py','CON','a\\b.py','classifier.py','CLASSIFIER.py','classifier.py/child'])
def test_invalid_destinations(tmp_path,destination):
    proposal,catalog=inputs();proposal['files'][1]['destination']=destination
    with pytest.raises(ValueError):assemble(tmp_path,proposal,catalog,LocalRunner)

def test_requires_checks_and_registered_ids(tmp_path):
    proposal,catalog=inputs();proposal['checks']=[]
    with pytest.raises(ValueError):assemble(tmp_path,proposal,catalog,LocalRunner)
    proposal,catalog=inputs();proposal['files'][0]['artifact_id']='unknown'
    with pytest.raises(KeyError):assemble(tmp_path,proposal,catalog,LocalRunner)

def test_integration_gate_is_small_and_stable(tmp_path):
    proposal,catalog=inputs();proposal['checks']=proposal['checks']*4
    with pytest.raises(MalformedResponse):assemble(tmp_path,proposal,catalog,LocalRunner)

def test_test_cannot_rewrite_delivered_source(tmp_path):
    proposal,catalog=inputs();proposal['checks'][0]['argv']=[sys.executable,'-c',"open('classifier.py','w').write('changed')"]
    result,_=assemble(tmp_path,proposal,catalog,LocalRunner)
    assert not result['passed']
