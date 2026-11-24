"""Host-owned artifact registration: immutable snapshots, provenance, delivery."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import re
import uuid
from .workspace import Workspace
from .journal import append_line

class ArtifactSession:
    def __init__(self, root, workspace, task_id, agent, version, upstream):
        self.store=Workspace('artifact-registry',root)
        self.workspace=workspace
        self.task_id,self.agent,self.version=task_id,agent,version
        self.upstream=upstream
        self.entries=[]

    @staticmethod
    def _target(value):
        if not isinstance(value,str) or not value or len(value)>240:
            raise ValueError('target must be a nonempty relative path')
        parts=value.split('/')
        if ('\\' in value or ':' in value or PurePosixPath(value).is_absolute()
                or any(part in {'','.','..'} for part in parts)
                or any(not re.fullmatch(r'[\w.-]+',part) for part in parts)
                or any(ord(c)<32 for c in value)):
            raise ValueError('target must be a portable relative artifact path')
        return value

    def submit(self, title, *, path=None, content=None, format='md', upstream_id=None, target=None):
        if not isinstance(title,str) or not title.strip(): raise ValueError('title is required')
        if sum(x is not None for x in (path,content,upstream_id))!=1:
            raise ValueError('provide exactly one of path, content or upstream_id')
        if format not in {'md','txt','py','json','csv','js','html','css','yaml','toml'}:
            raise ValueError('unsupported artifact format')
        target=self._target(target) if target is not None else None
        source=None
        if upstream_id is not None:
            if upstream_id not in self.upstream: raise ValueError('artifact is not an accepted direct dependency')
            parent=self.upstream[upstream_id]
            text=parent['content']; filename=target or parent['filename'];source=upstream_id
        elif path is not None:
            if not isinstance(path,str): raise ValueError('path must be text')
            text=self.workspace.read(path)
            filename=target or PurePosixPath(path.replace('\\','/')).name
        else:
            if not isinstance(content,str): raise ValueError('content must be text')
            text=content;filename=target
        ident='artifact-'+uuid.uuid4().hex
        filename=filename or ident+'.'+format
        revision=1+sum(e['title']==title for e in self.entries)
        relative=f'{self.task_id}/v{self.version}/{ident}/{filename}'
        self.store.write(relative,text)
        record=dict(id=ident,title=title,filename=filename,task_id=self.task_id,agent=self.agent,
            plan_version=self.version,revision=revision,sha256=hashlib.sha256(text.encode()).hexdigest(),
            source_artifact=source,snapshot=relative)
        self.entries.append(record)
        append_line(self.store.root/'registry.jsonl',record)
        return {k:v for k,v in record.items() if k!='snapshot'}

    def selected(self):
        # A portable target path identifies one current artifact. A later
        # registration replaces an earlier checkpoint even when its title
        # changed; all historical snapshots remain in the registry.
        selected = {}
        for entry in self.entries:
            selected[entry['filename'].casefold()] = entry
        return list(selected.values())

    def evidence(self):
        result={}
        for e in self.selected():
            if e['filename'].casefold() in {x.casefold() for x in result}:
                raise ValueError('artifact filenames collide; register with distinct source filenames or titles via content')
            text=self.store.read(e['snapshot'])
            if hashlib.sha256(text.encode()).hexdigest()!=e['sha256']:raise ValueError('registered snapshot changed')
            result[e['filename']]=text
        return result

    def catalog(self):
        return [{k:v for k,v in e.items() if k!='snapshot'} for e in self.selected()]

    def stage_retry_drafts(self, previous, prefix):
        """Give a retry read access to prior snapshots without accepting them."""
        drafts = []
        for entry in previous:
            content = self.store.read(entry["snapshot"])
            if hashlib.sha256(content.encode()).hexdigest() != entry["sha256"]:
                raise ValueError("retry draft integrity failure")
            path = f"{prefix}/drafts/{entry['id']}/{entry['filename']}"
            self.workspace.write(path, content)
            drafts.append({"title": entry["title"], "target": entry["filename"], "path": path})
        return drafts

    def publish(self, delivery):
        files=self.evidence()
        for e in self.selected():
            delivery.write(f'{self.task_id}/{e["filename"]}',files[e['filename']])
        delivery.write(f'_manifests/{self.task_id}.json',json.dumps(self.catalog(),ensure_ascii=False,indent=2))
