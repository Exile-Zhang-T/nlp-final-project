"""Group chat: several agents and a human sharing one conversation.

Requirement 2.1 asks for two topologies, and they are genuinely different:

* **Point-to-point** (``team.send``) -- addressed messages. A message has one
  recipient, and only that recipient's inbox holds it. Good for delegation and
  for private side conversations; it does not give anyone a shared picture.
* **Group chat** (this module) -- a single ordered transcript that every
  participant reads. Good for negotiation, for shared awareness of who is
  doing what, and for the human to intervene in front of the whole team.

Implementing only the first is a common way to pass a "multi-agent" checkbox
while missing what the requirement is actually after, so both exist here and
the report discusses when each is appropriate.

The transcript is append-only JSONL, for the same reason the task board is:
the shared picture is the thing everyone must agree on, and a log is the
simplest structure that cannot be silently rewritten.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Literal

from .attachments import TextStore
from .errors import TeamError
from .journal import TailReader, append_line

ParticipantKind = Literal["agent", "human"]
MessageKind = Literal["chat", "task", "system", "decision"]

DEFAULT_MAX_MESSAGES = 2000
DEFAULT_VIEW_LIMIT = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Participant:
    name: str
    kind: ParticipantKind = "agent"
    role: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "role": self.role}


@dataclass(frozen=True)
class RoomMessage:
    message_id: str
    sender: str
    content: str
    kind: MessageKind = "chat"
    at: str = field(default_factory=_now)
    sequence: int = 0
    attachment: dict | None = None

    def as_dict(self) -> dict:
        # The message's own kind is serialised as ``message_kind``: emitting it
        # as ``kind`` would collide with the log event's ``kind`` discriminator
        # when the two dicts are merged, and the replay would then reject every
        # record.
        return {
            "message_id": self.message_id,
            "sender": self.sender,
            "content": self.content,
            "message_kind": self.kind,
            "at": self.at,
            "sequence": self.sequence,
            "attachment": self.attachment,
        }

    def render(self, *, content_limit: int | None = None) -> str:
        marker = "" if self.kind == "chat" else f" ({self.kind})"
        content = self.content
        if content_limit is not None and len(content) > content_limit:
            content = content[:content_limit].rstrip() + "…"
        return f"[{self.sequence:03d}] {self.sender}{marker}: {content}" + (f" [message_id={self.message_id}]" if self.attachment else "")


class Room:
    """One shared conversation. Broadcast, not addressed."""

    def __init__(
        self,
        room_id: str,
        *,
        log_path: str | os.PathLike[str] | None = None,
        max_messages: int = DEFAULT_MAX_MESSAGES,
    ) -> None:
        self.room_id = room_id
        self.max_messages = max_messages
        self.log_path = Path(log_path) if log_path is not None else None
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.attachments = TextStore(self.log_path.parent / "attachments") if self.log_path else None
        self._participants: dict[str, Participant] = {}
        self._messages: list[RoomMessage] = []
        self._seq = 0
        #: Held across "allocate a sequence number -> append -> apply", which
        #: is the only way the transcript can stay ordered when several agents
        #: run at once. Without it two threads read the same ``_seq`` and post
        #: two messages with the same id, and the second ``_apply`` silently
        #: replaces the first in the transcript while both are on disk.
        self._lock = threading.RLock()
        self._replay()

    # -- persistence -------------------------------------------------------
    def _replay(self) -> None:
        """Load the transcript, tolerating an unreadable line.

        The reader used to let ``json.loads`` raise, so one torn write -- a
        crash mid-append -- made the whole transcript unloadable and the room
        could not be constructed at all. Bad lines now go to
        ``room_log.jsonl.corrupt`` and are counted rather than hidden.
        """
        if self.log_path is None:
            return
        self._tail = TailReader(self.log_path)
        self._tail.read(self._apply)

    @property
    def corrupt_lines(self) -> int:
        return getattr(self, "_tail", TailReader(Path(os.devnull))).corrupt

    def _apply(self, event: dict) -> None:
        kind = event.get("kind")
        if kind == "participant":
            participant = Participant(**event["participant"])
            self._participants[participant.name] = participant
        elif kind == "message":
            message = RoomMessage(
                message_id=event["message_id"],
                sender=event["sender"],
                content=event["content"],
                kind=event.get("message_kind", "chat"),
                at=event["at"],
                sequence=event["sequence"],
                attachment=event.get("attachment"),
            )
            self._messages.append(message)
            self._seq = max(self._seq, message.sequence)
        else:  # pragma: no cover - defensive
            raise TeamError(f"unknown room event kind: {kind!r}")

    def _commit(self, event: dict) -> None:
        with self._lock:
            self._apply(event)
            if self.log_path is not None:
                # Durable: one write, flushed and fsynced, so a committed message
                # survives a crash and never appears half-written to a reader.
                append_line(self.log_path, event)

    # -- membership --------------------------------------------------------
    def join(self, name: str, *, kind: ParticipantKind = "agent", role: str = "") -> Participant:
        with self._lock:
            if name in self._participants:
                return self._participants[name]
            participant = Participant(name=name, kind=kind, role=role)
            self._commit({"kind": "participant", "participant": participant.as_dict()})
            return participant

    def participants(self) -> list[Participant]:
        return sorted(self._participants.values(), key=lambda p: (p.kind != "human", p.name))

    def has(self, name: str) -> bool:
        return name in self._participants

    def agents(self) -> list[str]:
        return [p.name for p in self.participants() if p.kind == "agent"]

    def humans(self) -> list[str]:
        return [p.name for p in self.participants() if p.kind == "human"]

    # -- posting -----------------------------------------------------------
    def post(
        self,
        sender: str,
        content: str,
        *,
        kind: MessageKind = "chat",
    ) -> RoomMessage:
        # Everything that reads a shared counter and writes it back has to be
        # one critical section. Checking membership and the length limit here
        # rather than before the lock is not a style choice: two agents that
        # both saw "under the limit" would both post, and several agents that
        # all read the same ``_seq`` would all take the same message id.
        with self._lock:
            if sender not in self._participants:
                raise TeamError(
                    f"{sender!r} is not in room {self.room_id!r}; call join() first"
                )
            if len(self._messages) >= self.max_messages:
                raise TeamError(
                    f"room {self.room_id!r} reached its {self.max_messages}-message limit"
                )
            text = content.strip()
            if not text:
                raise TeamError("refusing to post an empty message")
            text, attachment = self.attachments.message(text) if self.attachments else (text, None)
            self._seq += 1
            message = RoomMessage(
                message_id=f"{self.room_id}-m{self._seq:04d}",
                sender=sender,
                content=text,
                kind=kind,
                sequence=self._seq,
                attachment=attachment,
            )
            self._commit({"kind": "message", **message.as_dict()})
            observer = getattr(self, "on_message", None)
            if observer is not None:
                observer(message)
            return message

    # -- reading -----------------------------------------------------------
    def read_message(self, member, message_id, offset=0, limit=8192):
        if not self.has(member): raise TeamError("not a room participant")
        message = next((m for m in self._messages if m.message_id == message_id), None)
        if message is None: raise TeamError("unknown message")
        if message.attachment:
            return self.attachments.read(message.attachment, offset, limit)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 8192:
            raise ValueError("invalid message range")
        return {"text":message.content[offset:offset+limit], "total_chars":len(message.content)}

    def transcript(self) -> list[RoomMessage]:
        return list(self._messages)

    def history(self, *, since: int = 0, limit: int | None = None) -> list[RoomMessage]:
        messages = [m for m in self._messages if m.sequence > since]
        if limit is not None:
            messages = messages[-limit:]
        return messages

    def render_for(
        self,
        member: str,
        *,
        limit: int = DEFAULT_VIEW_LIMIT,
        include_own: bool = True,
        content_limit: int | None = None,
    ) -> str:
        """The recent conversation as that member would read it.

        This is what gets injected into a prompt. Own messages are included by
        default because seeing what you already said is how an agent avoids
        repeating itself.
        """
        recent = self._messages[-limit:]
        if not include_own:
            recent = [m for m in recent if m.sender != member]
        if not recent:
            return ""
        roster = ", ".join(p.name for p in self.participants())
        header = f"Room {self.room_id} (participants: {roster}) - recent messages:"
        return "\n".join([header, *(m.render(content_limit=content_limit) for m in recent)])

    def last_from(self, sender: str) -> RoomMessage | None:
        for message in reversed(self._messages):
            if message.sender == sender:
                return message
        return None

    # -- introspection -----------------------------------------------------
    def stats(self) -> dict:
        by_sender: dict[str, int] = {}
        for message in self._messages:
            by_sender[message.sender] = by_sender.get(message.sender, 0) + 1
        return {
            "room_id": self.room_id,
            "participants": len(self._participants),
            "messages": len(self._messages),
            "by_sender": by_sender,
            "kinds": sorted({m.kind for m in self._messages}),
        }

    def __iter__(self) -> Iterator[RoomMessage]:  # pragma: no cover - convenience
        return iter(self._messages)


def render_transcript(room: Room, *, limit: int | None = None) -> str:
    """Human-readable transcript, used by the report and the demo."""
    messages = room.transcript() if limit is None else room.transcript()[-limit:]
    return "\n".join(m.render() for m in messages)
