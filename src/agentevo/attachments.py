"""Immutable text attachments and lossless, content-addressed context packing."""
import hashlib
import os
import uuid
import json
import re
from pathlib import Path

INLINE_LIMIT=2048
MAX_ATTACHMENT_BYTES=8*1024*1024
REVIEW_CHUNK_CHARS=48_000
MAX_EVIDENCE_CHUNKS=64

class TextStore:
    def __init__(self, root):
        self.root=Path(root)
        self.root.mkdir(parents=True,exist_ok=True)

    def put(self,text):
        data=text.encode('utf-8')
        if len(data)>MAX_ATTACHMENT_BYTES: raise ValueError('attachment exceeds 8 MiB')
        ident=hashlib.sha256(data).hexdigest()
        path=self.root/(ident+'.txt')
        if path.exists():
            if path.read_bytes()!=data: raise ValueError('attachment integrity failure')
        else:
            temporary=self.root/(uuid.uuid4().hex+'.tmp')
            try:
                with temporary.open('xb') as f:
                    f.write(data); f.flush(); os.fsync(f.fileno())
                os.replace(temporary,path)
            finally:
                temporary.unlink(missing_ok=True)
        return {'id':ident,'chars':len(text),'bytes':len(data),'sha256':ident}

    def read(self,reference,offset=0,limit=8192):
        ident=reference['id']
        if not re.fullmatch('[a-f0-9]{64}',ident): raise ValueError('invalid attachment id')
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=8192:
            raise ValueError('invalid attachment range')
        data=(self.root/(ident+'.txt')).read_bytes()
        if hashlib.sha256(data).hexdigest()!=ident: raise ValueError('attachment integrity failure')
        text=data.decode('utf-8')
        return {'text':text[offset:offset+limit],'offset':offset,'next_offset':min(len(text),offset+limit),'total_chars':len(text)}

    def message(self,text):
        if len(text)<=INLINE_LIMIT: return text,None
        ref=self.put(text)
        return text[:240]+f'\n[attachment {ref["id"]}; {ref["chars"]} characters; use read_message]',ref

    def pack(self,value):
        """Repeated/long strings become references; every byte remains recoverable."""
        contents={}
        def visit(v):
            if isinstance(v,str) and len(v)>512:
                ref=self.put(v); contents[ref['id']]=v
                return {'text_ref':ref}
            if isinstance(v,dict): return {k:visit(x) for k,x in v.items()}
            if isinstance(v,list): return [visit(x) for x in v]
            return v
        return {'structure':visit(value),'contents':contents}

def size(value):
    return len(json.dumps(value,ensure_ascii=False))

def prepare_evidence(
    store,
    evidence,
    summarize,
    budget=80000,
    *,
    chunk_chars=REVIEW_CHUNK_CHARS,
    on_progress=None,
    on_packed_size=None,
):
    """Deduplicate first; if needed inspect every full attachment chunk, never truncate."""
    packed=store.pack(evidence)
    packed_size = size(packed)
    if on_packed_size is not None:
        on_packed_size(packed_size)
    if packed_size <= budget:
        return packed
    if type(chunk_chars) is not int or not 1<=chunk_chars<=REVIEW_CHUNK_CHARS:
        raise ValueError(f'chunk_chars must be between 1 and {REVIEW_CHUNK_CHARS}')
    # Keep short attachments verbatim for the final review. Summarize a whole
    # attachment only while the mixed bundle still exceeds the context budget.
    contents = packed["contents"]
    notes = []
    result = {
        "structure": packed["structure"], "contents": contents, "attachment_reviews": notes,
        "coverage": "Every attachment character is included verbatim or covered by a fragment review.",
    }
    for ident in sorted(contents, key=lambda key: len(contents[key]), reverse=True):
        text = contents.pop(ident)
        total = len(notes) + (len(text) + chunk_chars - 1) // chunk_chars
        if total > MAX_EVIDENCE_CHUNKS:
            raise ValueError(f"evidence needs more than {MAX_EVIDENCE_CHUNKS} review chunks")
        for offset in range(0, len(text), chunk_chars):
            chunk = text[offset:offset + chunk_chars]
            end = offset + len(chunk)
            notes.append({"attachment": ident, "offset": offset, "end": end,
                          "observations": summarize(ident, offset, chunk)})
            if on_progress is not None:
                on_progress(len(notes), total, ident, offset, end)
        if size(result) <= budget:
            return result
    raise ValueError("review observations exceed context budget")
