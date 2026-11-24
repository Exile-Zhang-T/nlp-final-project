import json
import pytest
from agentevo.attachments import (
    REVIEW_CHUNK_CHARS,
    TextStore,
    prepare_evidence,
    size,
)
from agentevo.room import Room
from agentevo import build_scenario


def test_room_attachment_replay_and_ranges(tmp_path):
    path=tmp_path/'room.jsonl'
    room=Room('room',log_path=path);room.join('human',kind='human');room.join('engineer')
    text='中文 long message\n'*500
    message=room.post('human',text)
    assert len(message.content)<500
    assert text not in path.read_text(encoding='utf-8')
    restored=Room('room',log_path=path)
    assert restored.read_message('engineer',message.message_id,100,200)['text']==text[100:300]
    with pytest.raises(Exception): restored.read_message('outsider',message.message_id)
    assert restored.post('human',text).attachment==message.attachment
    assert len(list((tmp_path/'attachments').glob('*.txt')))==1


def test_private_attachment_permissions(tmp_path):
    with build_scenario(tmp_path/'run') as s:
        sent=s.team.send('engineer','writer','x'*10000)
        assert s.team.read_message('writer',sent.message_id,0,20)['text']=='x'*20
        with pytest.raises(Exception): s.team.read_message('researcher',sent.message_id)


def test_dedup_is_lossless(tmp_path):
    store=TextStore(tmp_path)
    text='同一文件内容'*2000
    packed=prepare_evidence(store,{'output':text,'write_args':text,'read_result':text},lambda *a:pytest.fail('no summarization needed'))
    assert len(packed['contents'])==1
    assert next(iter(packed['contents'].values()))==text
    assert size(packed)<20000


def test_large_evidence_checks_every_character(tmp_path):
    store=TextStore(tmp_path)
    text='a'*200001
    observed=[]
    def summarize(ident,offset,chunk):
        observed.append((offset,chunk));return {'observations':'checked','unresolved':[]}
    prepared=prepare_evidence(store,{'output':text},summarize)
    assert ''.join(chunk for _,chunk in observed)==text
    assert all(len(chunk) <= REVIEW_CHUNK_CHARS for _, chunk in observed)
    assert len(observed) < 10
    assert 'attachment_reviews' in prepared
    assert size(prepared)<80000


def test_evidence_review_reports_coverage_progress(tmp_path):
    store = TextStore(tmp_path)
    text = "evidence" * 20_000
    progress = []
    prepared = prepare_evidence(
        store,
        {"output": text},
        lambda ident, offset, chunk: {
            "observations": f"checked {len(chunk)}",
            "unresolved": [],
        },
        budget=10_000,
        on_progress=lambda *row: progress.append(row),
    )
    assert prepared["coverage"].startswith("Every attachment character")
    assert progress
    assert [row[0] for row in progress] == list(range(1, len(progress) + 1))
    assert progress[-1][1] == len(progress)
    assert progress[-1][4] == len(text)


def test_bundled_evidence_review_combines_small_attachments(tmp_path):
    store = TextStore(tmp_path)
    evidence = {
        f"artifact_{index}": f"{index}:" + ("evidence" * 2_000)
        for index in range(8)
    }
    calls = []

    def summarize(ident, offset, chunk):
        calls.append((ident, offset, chunk))
        return {"observations": f"checked {len(chunk)}", "unresolved": []}

    prepared = prepare_evidence(
        store,
        evidence,
        summarize,
        budget=10_000,
        bundle=True,
    )

    assert 0 < len(calls) < len(evidence)
    assert all(len(chunk) <= REVIEW_CHUNK_CHARS for _, _, chunk in calls)
    assert len(prepared["attachment_reviews"]) == len(calls)


def test_attachment_tampering_is_detected(tmp_path):
    store=TextStore(tmp_path);ref=store.put('original')
    (tmp_path/(ref['id']+'.txt')).write_text('changed')
    with pytest.raises(ValueError):store.read(ref)
