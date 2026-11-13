"""Team coordination: roster, durable mailbox, and a shared task board.

Covers assignment requirement 2.1 without depending on any third-party
orchestration plugin:

* **Roster** -- one Lead plus named teammates, each with capability tags so the
  Lead can delegate by skill rather than round-robin.
* **Durable mailbox** -- any member may message any other member. A message to
  an offline member is queued and delivered when that member wakes. Storage is
  an append-only JSONL log, so state survives a restart.
* **Task board** -- tasks carry dependencies (a DAG) and every mutation is
  compare-and-set on a revision counter, so two members cannot silently
  overwrite each other.

The log is the source of truth; in-memory state is a projection replayed at
construction time. That mirrors how the production harness behaves and makes
crash-recovery testable.
"""

from __future__ import annotations

from .attachments import TextStore

import json
import os
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Literal

from .locking import exclusive_file_lock
from .journal import TailReader, append_line as journal_append
from .errors import (
    DependencyCycle,
    DuplicateMember,
    MailboxFull,
    MemberLimitReached,
    MessageTooLarge,
    StaleRevision,
    TaskAlreadyClaimed,
    TaskAlreadyDone,
    TaskBlocked,
    TaskLimitReached,
    TeamError,
    UnknownMember,
    UnknownTask,
)

Role = Literal["lead", "teammate"]
MemberStatus = Literal["idle", "running", "inactive", "failed"]
TaskStatus = Literal["open", "in_progress", "done", "cancelled"]

DEFAULT_MAX_MEMBERS = 8
DEFAULT_MAX_TASKS = 256
DEFAULT_MAX_PENDING_PER_MEMBER = 64
DEFAULT_MAX_MESSAGE_BYTES = 65_536


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Member:
    name: str
    role: Role
    skills: tuple[str, ...] = ()
    status: MemberStatus = "idle"

    @property
    def is_lead(self) -> bool:
        return self.role == "lead"

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "role": self.role,
            "skills": list(self.skills),
            "status": self.status,
        }


@dataclass
class Task:
    task_id: str
    title: str
    details: str = ""
    deps: tuple[str, ...] = ()
    write_scopes: tuple[str, ...] = ()
    status: TaskStatus = "open"
    owner: str | None = None
    revision: int = 0
    #: What this task produced, as fields rather than as prose.
    #:
    #: The team already had a chat, and a chat is a bad place to put a result
    #: that someone downstream depends on: the room view is the last twenty
    #: messages, so a fan-in wider than roughly ten contributors loses the
    #: earliest answers. Measured at twelve shards: the combiner saw shards 3-12,
    #: summed those ten, and delivered a wrong total it had already described as
    #: incomplete.
    #:
    #: A result field cannot scroll away. It is still just text (requirement
    #: 2.4), it lives on the task it belongs to, and a reader sees every one of
    #: them regardless of how much conversation happened in between.
    result: dict[str, str] = field(default_factory=dict)

    @property
    def is_done(self) -> bool:
        return self.status == "done"

    def as_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "details": self.details,
            "deps": list(self.deps),
            "write_scopes": list(self.write_scopes),
            "status": self.status,
            "owner": self.owner,
            "revision": self.revision,
            "result": dict(self.result),
        }


@dataclass(frozen=True)
class Message:
    message_id: str
    sender: str
    target: str
    content: str
    created_at: str
    sequence: int
    attachment: dict | None = None

    def as_dict(self) -> dict:
        return {
            "message_id": self.message_id,
            "sender": self.sender,
            "target": self.target,
            "content": self.content,
            "created_at": self.created_at,
            "sequence": self.sequence,
            "attachment": self.attachment,
        }


@dataclass(frozen=True)
class Delivery:
    """Outcome of a send: ``accepted`` means it landed in a live inbox."""

    message_id: str
    status: Literal["accepted", "queued"]

    @property
    def delivered_now(self) -> bool:
        return self.status == "accepted"


class Team:
    """Roster + mailbox + task board, persisted as an append-only JSONL log."""

    def __init__(
        self,
        log_path: str | os.PathLike[str],
        *,
        max_members: int = DEFAULT_MAX_MEMBERS,
        max_tasks: int = DEFAULT_MAX_TASKS,
        max_pending_per_member: int = DEFAULT_MAX_PENDING_PER_MEMBER,
        max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_members = max_members
        self.max_tasks = max_tasks
        self.max_pending_per_member = max_pending_per_member
        self.max_message_bytes = max_message_bytes
        self._clock = clock

        self._members: dict[str, Member] = {}
        self._tasks: dict[str, Task] = {}
        self.attachments = TextStore(self.log_path.parent / "attachments")
        self._messages: dict[str, Message] = {}
        #: member -> message ids addressed to that member, in send order. This
        #: is an index, not a queue: ids stay here after delivery so the
        #: recipient can still read them. ``_acknowledged`` is what advances
        #: the message out of the inbox.
        self._pending: dict[str, list[str]] = {}
        #: Messages the transport handed over because the recipient was awake.
        #: Informational only -- it is what ``Delivery.status`` reports.
        self._delivered: set[str] = set()
        #: Messages the recipient has actually read. Only this removes a message
        #: from ``inbox()``.
        self._acknowledged: set[str] = set()
        self._task_seq = 0
        self._message_seq = 0
        self._tail = TailReader(self.log_path)
        self._reload()

    # -- persistence -------------------------------------------------------
    def _append(self, event: dict) -> None:
        # Durable append: one write of the whole line, flushed and fsynced, so
        # a completed commit is on disk and a reader never sees half a line.
        journal_append(self.log_path, event, sort_keys=False)

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        """Serialise the complete read-modify-write on every supported OS."""
        with exclusive_file_lock(self.log_path.with_name(self.log_path.name + ".lock")):
            yield

    def _reload(self) -> None:
        """Rebuild every projection from the log on disk.

        Used at construction and whenever the log is replaced underneath us.
        The incremental path is :meth:`_follow`; re-applying a line twice would
        append the same message id to ``_pending`` a second time, which is why
        following reads only what is new rather than replaying history.
        """
        self._members.clear()
        self._tasks.clear()
        self._messages.clear()
        self._pending.clear()
        self._delivered.clear()
        self._acknowledged.clear()
        self._task_seq = 0
        self._message_seq = 0
        self._tail.reset()
        self._tail.read(self._apply)

    def _follow(self) -> None:
        """Apply whatever other writers appended since the last read.

        The commit path used to rebuild every projection from the whole log,
        which made each write cost O(everything the team had ever done). It
        only has to see what is new -- and, because each line is applied once,
        the duplication the full rebuild was working around cannot happen.
        """
        self._tail.read(self._apply)
        if self._tail.replaced:
            # The log was rewritten, so patching cannot be trusted.
            self._reload()

    def _apply(self, event: dict) -> None:
        kind = event.get("kind")
        if kind == "member":
            member = Member(
                name=event["name"],
                role=event["role"],
                skills=tuple(event.get("skills", ())),
                status=event.get("status", "idle"),
            )
            self._members[member.name] = member
            self._pending.setdefault(member.name, [])
        elif kind == "member_status":
            member = self._members.get(event["name"])
            if member is not None:
                member.status = event["status"]
        elif kind == "task":
            task = Task(
                task_id=event["task_id"],
                title=event["title"],
                details=event.get("details", ""),
                deps=tuple(event.get("deps", ())),
                write_scopes=tuple(event.get("write_scopes", ())),
                status=event.get("status", "open"),
                owner=event.get("owner"),
                revision=event.get("revision", 0),
                result=dict(event.get("result") or {}),
            )
            self._tasks[task.task_id] = task
            self._task_seq = max(self._task_seq, _numeric_suffix(task.task_id))
        elif kind == "task_update":
            task = self._tasks[event["task_id"]]
            task.status = event["status"]
            task.owner = event.get("owner")
            task.revision = event["revision"]
            if "deps" in event:
                task.deps = tuple(event["deps"])
            if "result" in event:
                # Replace, not merge: a result is what the task now claims, and
                # merging would let a second write silently keep stale fields
                # from a first one that turned out to be wrong.
                task.result = dict(event["result"] or {})
        elif kind == "message":
            message = Message(
                message_id=event["message_id"],
                sender=event["sender"],
                target=event["target"],
                content=event["content"],
                created_at=event["created_at"],
                sequence=event["sequence"],
                attachment=event.get("attachment"),
            )
            self._messages[message.message_id] = message
            self._message_seq = max(self._message_seq, message.sequence)
            self._pending.setdefault(message.target, []).append(message.message_id)
        elif kind == "delivered":
            # Kept for logs written by the earlier build, where "delivered" also
            # removed the message from the recipient's queue. That made a live
            # recipient's mail permanently unreadable, so the removal is gone;
            # replaying an old log through this branch is the corrected
            # behaviour, not a regression.
            message_id = event["message_id"]
            self._delivered.add(message_id)
        elif kind == "acknowledged":
            self._acknowledged.add(event["message_id"])
        else:  # pragma: no cover - defensive
            raise TeamError(f"unknown event kind in log: {kind!r}")

    def _commit(self, event: dict) -> None:
        # Read-modify-write under a lock. The reload is what makes a stale
        # in-memory view visible to the compare-and-set check: without it, the
        # `expected_revision` a caller passes is compared against a projection
        # that may already be behind the file.
        with self._exclusive():
            self._follow()
            self._append(event)
            # Applied by reading it back, not by mutating the projection here.
            # Doing both is how a message ended up in the inbox twice: the
            # direct apply survived and the next follow re-applied the line.
            self._follow()

    def _commit_checked(
        self,
        *,
        task_id: str,
        expected_revision: int | None,
        build: Callable[[Task], dict],
    ) -> Task:
        """Compare-and-set inside the lock, which is the only place it works.

        Checking the revision before taking the lock is what made the
        cross-process case fail: every process passed the check against its own
        stale projection and then appended its own claim. The decision and the
        append have to be the same critical section.

        ``build`` receives the freshly loaded task and returns the event to
        commit, raising whatever the operation considers a refusal.

        ``expected_revision=None`` means "I hold no snapshot; decide from the
        log". That is not a weaker check, it is the right one for a caller whose
        intent is conditional on current state rather than on a version it once
        read -- see :meth:`claim_available`.
        """
        with self._exclusive():
            self._follow()
            task = self.get_task(task_id)
            if expected_revision is not None:
                self._check_revision(task, expected_revision)
            event = build(task)
            self._append(event)
            self._follow()
            return self.get_task(task_id)

    def _commit_built(self, build: Callable[[], dict | None]) -> dict | None:
        """Reload, build the event, apply it and append -- under one lock.

        Anything whose *identity* comes from the log -- a message or task id
        and the sequence number behind it -- has to be allocated here rather
        than by the caller. Allocating outside the lock and only appending
        inside it is a race that costs data: every writer computes the same
        next id from its own projection, so concurrent writers collide, and
        the replay then collapses their events into whichever one landed last.

        ``build`` may return ``None`` to mean "nothing to write" (an
        idempotent no-op); no event is appended in that case.
        """
        with self._exclusive():
            self._follow()
            event = build()
            if event is None:
                return None
            self._append(event)
            self._follow()
            return event

    # -- roster ------------------------------------------------------------
    def add_member(
        self,
        name: str,
        *,
        role: Role = "teammate",
        skills: tuple[str, ...] | list[str] = (),
    ) -> Member:
        def build() -> dict:
            # Decided inside the lock so two processes adding the same name
            # cannot both pass a stale duplicate check and append.
            if name in self._members:
                raise DuplicateMember(f"member {name!r} already exists")
            if len(self._members) >= self.max_members:
                raise MemberLimitReached(
                    f"team already has {len(self._members)} members "
                    f"(max {self.max_members})"
                )
            member = Member(name=name, role=role, skills=tuple(skills))
            return {**member.as_dict(), "kind": "member"}

        self._commit_built(build)
        return self.get_member(name)

    def get_member(self, name: str) -> Member:
        try:
            return self._members[name]
        except KeyError as exc:
            raise UnknownMember(f"no member named {name!r}") from exc

    def set_status(self, name: str, status: MemberStatus) -> None:
        self.get_member(name)  # raises UnknownMember
        self._commit({"kind": "member_status", "name": name, "status": status})

    def roster(self) -> list[Member]:
        return sorted(self._members.values(), key=lambda m: (not m.is_lead, m.name))

    def members_with_skill(self, skill: str) -> list[Member]:
        return [m for m in self.roster() if skill in m.skills]

    # -- mailbox -----------------------------------------------------------
    def read_message(self, member, message_id, offset=0, limit=8192):
        self.get_member(member)
        message = self._messages.get(message_id)
        if message is None or member not in {message.sender, message.target}:
            raise TeamError("message unavailable to this member")
        if message.attachment: return self.attachments.read(message.attachment, offset, limit)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 8192:
            raise ValueError("invalid message range")
        return {"text":message.content[offset:offset+limit], "total_chars":len(message.content)}

    def send(self, sender: str, target: str, content: str) -> Delivery:
        self.get_member(sender)
        self.get_member(target)

        content, attachment = self.attachments.message(content)
        size = len(content.encode("utf-8"))
        if size > self.max_message_bytes:
            raise MessageTooLarge(
                f"message is {size} bytes (limit {self.max_message_bytes})"
            )

        def build() -> dict:
            # The id and the mailbox-cap check both belong inside the lock: the
            # id because a stale counter collides with a concurrent writer, the
            # cap because the queue may have moved since this object last read
            # the log.
            self.get_member(sender)
            self.get_member(target)
            queue = self._pending.setdefault(target, [])
            unread = [mid for mid in queue if mid not in self._acknowledged]
            if len(unread) >= self.max_pending_per_member:
                raise MailboxFull(
                    f"{target!r} already has {len(unread)} unread messages "
                    f"(limit {self.max_pending_per_member})"
                )
            self._message_seq += 1
            return {
                "kind": "message",
                "message_id": f"msg-{self._message_seq:04d}",
                "sender": sender,
                "target": target,
                "content": content,
                "attachment": attachment,
                "created_at": self._clock().isoformat(),
                "sequence": self._message_seq,
            }

        event = self._commit_built(build)
        message_id = event["message_id"]  # build never returns None here

        # A live (idle or running) member receives immediately; anything else
        # stays queued until it wakes.
        if self._members[target].status in {"idle", "running"}:
            self._commit(
                {"kind": "delivered", "message_id": message_id, "target": target}
            )
            return Delivery(message_id=message_id, status="accepted")
        return Delivery(message_id=message_id, status="queued")

    def inbox(self, name: str) -> list[Message]:
        """Messages addressed to ``name`` that it has not read yet, oldest first.

        Reading is what removes a message from the inbox, not delivery. The
        distinction matters because an agent is only "awake" between sub-tasks:
        a message that arrives while it is running is delivered immediately, and
        it still has to be waiting on the next turn.
        """
        self.get_member(name)
        ids = self._pending.get(name, [])
        return [self._messages[i] for i in ids if i not in self._acknowledged]

    def acknowledge(self, name: str, message_id: str) -> None:
        """Mark a message as read. Idempotent, and durable like everything else."""
        self.get_member(name)
        if message_id not in self._messages:
            raise TeamError(f"no message {message_id!r}")
        if message_id in self._acknowledged:
            return
        self._commit(
            {"kind": "acknowledged", "message_id": message_id, "target": name}
        )

    def transcript(self) -> list[Message]:
        return sorted(self._messages.values(), key=lambda m: m.sequence)

    # -- task board --------------------------------------------------------
    def add_task(
        self,
        title: str,
        *,
        details: str = "",
        deps: tuple[str, ...] | list[str] = (),
        write_scopes: tuple[str, ...] | list[str] = (),
        owner: str | None = None,
    ) -> Task:
        wanted = tuple(deps)
        scopes = tuple(write_scopes)

        def build() -> dict:
            # As in send(): the sequence number, the board cap and the
            # dependency check are all decided from the freshly reloaded log.
            active = [t for t in self._tasks.values() if t.status != "cancelled"]
            if len(active) >= self.max_tasks:
                raise TaskLimitReached(
                    f"board already holds {len(active)} active tasks "
                    f"(max {self.max_tasks})"
                )
            for dep in wanted:
                if dep not in self._tasks:
                    raise UnknownTask(f"dependency {dep!r} does not exist")
            self._task_seq += 1
            if owner is not None:
                # Assigning at creation, rather than at first claim, is what
                # makes an assignment real. Without it any member can claim any
                # open task -- which is right for work the Lead leaves on the
                # queue, and wrong for work the Lead has already decided who
                # does. Measured: a model working on task 1 claimed task 2,
                # completed it, and the scheduler then failed to claim its own
                # plan ("already done"), 2 runs out of 18.
                self.get_member(owner)
            return {
                "kind": "task",
                "task_id": f"task-{self._task_seq}",
                "title": title,
                "details": details,
                "deps": list(wanted),
                "write_scopes": list(scopes),
                "status": "open",
                "owner": owner,
                "revision": 0,
            }

        event = self._commit_built(build)
        return self.get_task(event["task_id"])  # build never returns None here

    def get_task(self, task_id: str) -> Task:
        try:
            return self._tasks[task_id]
        except KeyError as exc:
            raise UnknownTask(f"no task {task_id!r}") from exc

    def list_tasks(self, *, include_cancelled: bool = False) -> list[Task]:
        tasks = list(self._tasks.values())
        if not include_cancelled:
            tasks = [t for t in tasks if t.status != "cancelled"]
        return sorted(tasks, key=lambda t: _numeric_suffix(t.task_id))

    def ready_tasks(self) -> list[Task]:
        """Open tasks whose dependencies are all complete."""
        return [
            t
            for t in self.list_tasks()
            if t.status == "open" and self.dependencies_met(t.task_id)
        ]

    def dependencies_met(self, task_id: str) -> bool:
        task = self.get_task(task_id)
        return all(
            self._tasks[dep].status == "done" for dep in task.deps if dep in self._tasks
        )

    def add_dependency(self, task_id: str, depends_on: str) -> Task:
        """Add a dependency edge, rejecting anything that would create a cycle."""
        def build() -> dict | None:
            # The revision is computed from the freshly loaded task, so a
            # concurrent writer's update is not silently overwritten by one
            # derived from a projection this object read earlier.
            task = self.get_task(task_id)
            self.get_task(depends_on)
            if task_id == depends_on:
                raise DependencyCycle(f"{task_id!r} cannot depend on itself")
            if _reaches(self._tasks, depends_on, task_id):
                raise DependencyCycle(
                    f"adding {task_id!r} -> {depends_on!r} would close a cycle"
                )
            if depends_on in task.deps:
                return None  # already an edge: idempotent, nothing to write
            return {
                "kind": "task_update",
                "task_id": task_id,
                "status": task.status,
                "owner": task.owner,
                "revision": task.revision + 1,
                "deps": [*task.deps, depends_on],
            }

        self._commit_built(build)
        return self.get_task(task_id)

    def _claim_plan(self, task: Task, task_id: str, member: str) -> dict:
        self.get_member(member)
        if task.status == "done":
            raise TaskAlreadyDone(f"{task_id!r} is already done")
        if task.status == "cancelled":
            raise TaskAlreadyDone(f"{task_id!r} was cancelled and cannot be claimed")
        if task.owner is not None and task.owner != member:
            raise TaskAlreadyClaimed(
                f"{task_id!r} is owned by {task.owner!r}, not {member!r}"
            )
        if not self.dependencies_met(task_id):
            blocked = [d for d in task.deps if self._tasks[d].status != "done"]
            raise TaskBlocked(f"{task_id!r} is waiting on {blocked}")
        return {
            "kind": "task_update",
            "task_id": task_id,
            "status": "in_progress",
            "owner": member,
            "revision": task.revision + 1,
        }

    def claim(self, task_id: str, member: str, *, expected_revision: int) -> Task:
        return self._commit_checked(
            task_id=task_id,
            expected_revision=expected_revision,
            build=lambda task: self._claim_plan(task, task_id, member),
        )

    def claim_available(self, task_id: str, member: str) -> Task:
        """Claim a task if it is still available, without a stale snapshot.

        The orchestrator reads the board and *then* decides, so it must pass the
        revision it read -- anything else would let two schedulers both "win".
        An agent calling a tool is in the opposite position: it has no snapshot,
        and its intent is conditional on the current state ("I'll take that one
        if nobody has"). Forcing it to read a revision and pass it back turns an
        ordinary race into a revision conflict the model cannot interpret, and
        the conflict is indistinguishable from the real answer "someone else
        has it".

        The checks are the same ones :meth:`claim` makes, and they run inside the
        lock against the freshly replayed task, so this is not a weaker path --
        it is the same path with "which version did you read" removed.
        """
        return self._commit_checked(
            task_id=task_id,
            expected_revision=None,
            build=lambda task: self._claim_plan(task, task_id, member),
        )

    def complete(self, task_id: str, member: str, *, expected_revision: int) -> Task:
        def plan(task: Task) -> dict:
            # You can only finish work you hold. The earlier rule -- "refuse
            # only if somebody *else* owns it" -- let any member mark an
            # unclaimed task done, which is not a permission question but a
            # plan-corruption one: an agent that calls `task_board` while
            # working on task 1 can silently retire task 2, and the scheduler
            # then fails to claim a task that "is already done". Measured, with
            # a real model: 2 of 16 runs in the first pilot died that way.
            if task.owner != member:
                holder = f"owned by {task.owner!r}" if task.owner else "unclaimed"
                raise TaskAlreadyClaimed(
                    f"{task_id!r} cannot be completed by {member!r}: it is {holder}"
                )
            return {
                "kind": "task_update",
                "task_id": task_id,
                "status": "done",
                "owner": member,
                "revision": task.revision + 1,
            }

        return self._commit_checked(
            task_id=task_id, expected_revision=expected_revision, build=plan
        )

    def release(self, task_id: str, member: str, *, expected_revision: int) -> Task:
        def plan(task: Task) -> dict:
            # Same rule as complete(), for the same reason: releasing a task
            # nobody holds is meaningless, and letting it through gives a model
            # a way to reset somebody else's queue entry.
            if task.owner != member:
                holder = f"owned by {task.owner!r}" if task.owner else "unclaimed"
                raise TaskAlreadyClaimed(
                    f"{task_id!r} cannot be released by {member!r}: it is {holder}"
                )
            return {
                "kind": "task_update",
                "task_id": task_id,
                "status": "open",
                "owner": None,
                "revision": task.revision + 1,
            }

        return self._commit_checked(
            task_id=task_id, expected_revision=expected_revision, build=plan
        )

    def set_result(
        self,
        task_id: str,
        member: str,
        result: dict[str, str],
        *,
        expected_revision: int,
    ) -> Task:
        """Publish what this task produced, as named fields.

        Only the owner may write it, for the same reason only the owner may
        finish it: a result is a claim about work you did. ``status`` is left
        alone -- publishing a result and being done with the task are two
        decisions, and a task that publishes a partial result and then fails is
        a useful state to be able to represent.
        """

        def plan(task: Task) -> dict:
            if task.owner != member:
                holder = f"owned by {task.owner!r}" if task.owner else "unclaimed"
                raise TaskAlreadyClaimed(
                    f"{task_id!r} cannot carry a result from {member!r}: it is {holder}"
                )
            return {
                "kind": "task_update",
                "task_id": task_id,
                "status": task.status,
                "owner": task.owner,
                "revision": task.revision + 1,
                "result": {str(k): str(v) for k, v in result.items()},
            }

        return self._commit_checked(
            task_id=task_id, expected_revision=expected_revision, build=plan
        )

    def cancel(self, task_id: str, *, expected_revision: int) -> Task:
        def plan(task: Task) -> dict:
            return {
                "kind": "task_update",
                "task_id": task_id,
                "status": "cancelled",
                "owner": None,
                "revision": task.revision + 1,
            }

        return self._commit_checked(
            task_id=task_id, expected_revision=expected_revision, build=plan
        )

    def overlapping_scopes(self) -> list[tuple[str, str, str]]:
        """Pairs of in-progress tasks that plan to touch the same path.

        Advisory only -- it never blocks a claim, exactly like the production
        harness's file hints. The report uses it to explain write conflicts.
        """
        in_progress = [t for t in self.list_tasks() if t.status == "in_progress"]
        clashes: list[tuple[str, str, str]] = []
        for i, left in enumerate(in_progress):
            for right in in_progress[i + 1 :]:
                shared = set(left.write_scopes) & set(right.write_scopes)
                for scope in sorted(shared):
                    clashes.append((left.task_id, right.task_id, scope))
        return clashes

    @staticmethod
    def _check_revision(task: Task, expected_revision: int) -> None:
        if task.revision != expected_revision:
            raise StaleRevision(
                f"{task.task_id!r} is at revision {task.revision}, "
                f"caller used {expected_revision}"
            )

    # -- introspection -----------------------------------------------------
    def snapshot(self) -> dict:
        return {
            "members": [m.as_dict() for m in self.roster()],
            "tasks": [t.as_dict() for t in self.list_tasks(include_cancelled=True)],
            "messages": [m.as_dict() for m in self.transcript()],
            "unread": {
                name: [mid for mid in ids if mid not in self._acknowledged]
                for name, ids in self._pending.items()
                if any(mid not in self._acknowledged for mid in ids)
            },
        }

    def __iter__(self) -> Iterator[Member]:  # pragma: no cover - convenience
        return iter(self.roster())


def _numeric_suffix(task_id: str) -> int:
    try:
        return int(task_id.rsplit("-", 1)[-1])
    except (ValueError, IndexError):  # pragma: no cover - defensive
        return 0


def _reaches(tasks: dict[str, Task], start: str, goal: str) -> bool:
    """True when following dependencies from ``start`` eventually hits ``goal``."""
    seen: set[str] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        if current == goal:
            return True
        if current in seen:
            continue
        seen.add(current)
        task = tasks.get(current)
        if task is not None:
            stack.extend(task.deps)
    return False
