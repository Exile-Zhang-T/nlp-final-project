"""Host-owned artifact registration: immutable snapshots, provenance, delivery."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import re
import uuid
from .workspace import Workspace
from .review_flow import checked_findings
from .journal import append_line

class ArtifactSession:
    def __init__(self, root, workspace, task_id, agent, version, upstream, *, review_subjects=None, review_project=None):
        self.store=Workspace('artifact-registry',root)
        self.workspace=workspace
        self.task_id,self.agent,self.version=task_id,agent,version
        self.upstream=upstream
        self.review_subjects = upstream if review_subjects is None else review_subjects
        self.review_project = review_project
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

    def submit(self, title, *, path=None, content=None, format='md', upstream_id=None, target=None, replaces=None, blocking_findings=None):
        if not isinstance(title,str) or not title.strip(): raise ValueError('title is required')
        if sum(x is not None for x in (path,content,upstream_id))!=1:
            raise ValueError('provide exactly one of path, content or upstream_id')
        if format not in {'md','txt','py','json','csv','js','html','css','yaml','toml'}:
            raise ValueError('unsupported artifact format')
        target=self._target(target) if target is not None else None
        if blocking_findings is not None:
            checked_findings(blocking_findings, self.review_subjects)
        source=None
        if upstream_id is not None:
            if upstream_id not in self.upstream: raise ValueError('artifact is not an accepted direct dependency')
            parent=self.upstream[upstream_id]
            text=parent['content']; filename=target or parent['filename'];source=upstream_id
        elif path is not None:
            if not isinstance(path,str): raise ValueError('path must be text')
            text=self.workspace.read(path)
            if self.review_project:
                root = self.workspace.path_of(self.review_project)
                actual = self.workspace.path_of(path)
                if actual.is_relative_to(root):
                    tested_path = actual.relative_to(root).as_posix()
                    if target and target != tested_path:
                        raise ValueError(f"target differs from tested project path {tested_path}")
                    target = self._target(tested_path)
            filename=target or PurePosixPath(path.replace('\\','/')).name
        else:
            if not isinstance(content,str): raise ValueError('content must be text')
            text=content;filename=target
        project_path = target
        if path is not None:
            project_path = target or filename
        if upstream_id is not None:
            project_path = target or parent.get("project_path")
        if replaces is not None:
            if replaces not in self.upstream or upstream_id is not None:
                raise ValueError("replaces must name an upstream artifact revised with new content")
            previous = self.upstream[replaces]
            project_path = project_path or previous.get("project_path")
            if text == previous["content"] and project_path == previous.get("project_path"):
                raise ValueError("replacement has identical content and layout")
            filename = project_path or filename or previous["filename"]
        ident='artifact-'+uuid.uuid4().hex
        filename=filename or ident+'.'+format
        for entry in self.selected():
            if entry["filename"].casefold() == filename.casefold() and entry["title"] != title:
                raise ValueError(f"{filename} already belongs to {entry['title']!r}; reuse that title "
                                 "to revise it or provide a distinct target for a different file")
        revision=1+sum(e['title']==title for e in self.entries)
        relative=f'{self.task_id}/v{self.version}/{ident}/{filename}'
        self.store.write(relative,text)
        record=dict(id=ident,title=title,filename=filename,task_id=self.task_id,agent=self.agent,
            plan_version=self.version,revision=revision,sha256=hashlib.sha256(text.encode()).hexdigest(),
            source_artifact=source,snapshot=relative)
        if blocking_findings is not None:
            record["blocking_findings"] = blocking_findings
        if project_path:
            record["project_path"] = project_path
        if replaces:
            record["replaces"] = replaces
        self.entries.append(record)
        append_line(self.store.root/'registry.jsonl',record)
        return {k:v for k,v in record.items() if k!='snapshot'}

    def selected(self):
        # Latest registration for a title wins; old versions stay in the registry.
        return list({e['title']:e for e in self.entries}.values())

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
            drafts.append({"title": entry["title"], "target": entry["filename"], "path": path,
                           **{key: entry[key] for key in ("replaces", "blocking_findings") if key in entry}})
        return drafts

    def publish(self, delivery):
        files=self.evidence()
        for e in self.selected():
            delivery.write(f'{self.task_id}/{e["filename"]}',files[e['filename']])
        delivery.write(f'_manifests/{self.task_id}.json',json.dumps(self.catalog(),ensure_ascii=False,indent=2))
