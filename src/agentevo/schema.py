"""Which version of the on-disk format a record was written in, and how to read it.

Every log in this project is append-only JSONL, which is what makes a store
survivable and readable. It is also what made the format **unversioned**: a
record was just a flat dict, and the reader had no way to tell "this line
predates a field" from "this line is from a build that knows something this
one does not". Two concrete failures came out of that, both measured on this
codebase rather than imagined:

**One unknown field made the whole store unloadable.** ``Episode`` and
``Lesson`` were rebuilt with ``cls(**payload)``, so a record carrying a key the
dataclass does not declare raised ``TypeError`` inside the read callback --
past the point where the tolerant reader could quarantine it::

    Episode.__init__() got an unexpected keyword argument 'a_field_from_a_newer_build'

That means the *safe* direction of a schema change (deploy a newer build that
adds a field, then roll back) was the one that took the store down. Dropping a
field is a breaking change and should hurt; adding one must not.

**Derived values were storable.** ``weight``, ``status`` and friends are
computed from the logs by design -- the module docstring says so -- but nothing
stopped a payload from carrying them, and a payload that did raised the same
``TypeError``::

    Lesson.__init__() got an unexpected keyword argument 'weight'

So this module does two things. It defines the current version and marks new
records with it, and it defines what a read of an older record means.

The rules, in the order they matter:

1. **Adding an optional field is not a version bump.** Readers ignore fields
   they do not know, so a newer build's extra keys are simply not seen. This
   is what makes a rollback survivable.
2. **Changing the meaning of an existing field is a version bump.** An old
   build cannot detect that by inspection: ``score`` changing from 0-1 to 0-100
   still parses. The envelope is the only place that fact can live.
3. **A record from a newer version is refused, not guessed at.** It is counted
   and skipped, and ``agentevo.doctor`` says so and exits non-zero. Running on
   a partial memory while believing it is complete is the failure mode this
   avoids; the operator gets told to upgrade.
4. **Derived fields are dropped when an old record is normalised.** They are
   recomputable, so dropping them loses nothing, and keeping them is how the
   projection and the log drift apart.
"""

from __future__ import annotations

from typing import Callable

SCHEMA_KEY = "schema"
"""The envelope key. Stripped before a payload reaches a store's own reader."""

SCHEMA_VERSION = 2
"""What this build writes."""

BASE_VERSION = 1
"""What a record without an envelope is assumed to be.

Every log written before versioning existed is v1. There is no separate
"version 0": an unmarked record is not unknown, it is the format that was
current until the envelope was added.
"""

DERIVED_FIELDS = frozenset(
    {
        "weight",
        "status",
        "evidence_count",
        "recall_coverage",
        "healthy",
        "succeeded",
        "exhausted_budget",
        "recalled",
    }
)
"""Computed from the logs, never stored.

Dropped during migration rather than preserved: a stored copy of a derived
value is a second source of truth that no one recomputes, which is precisely
the desynchronisation the storage layer is built to avoid.
"""


class UnsupportedSchema(ValueError):
    """A record declares a format version this build does not know.

    Raised only where skipping would be *worse* than stopping -- a task-board
    or room event whose kind this build cannot replay. An unknown record in a
    memory log is counted and skipped instead; see :func:`normalize`.
    """

    def __init__(self, version: int) -> None:
        self.version = version
        super().__init__(
            f"record declares {SCHEMA_KEY}={version}, but this build reads up to "
            f"{SCHEMA_VERSION}. The store was written by a newer build; upgrade "
            "before reading it."
        )


def declared_version(payload: dict) -> int:
    """The version a payload claims, defaulting to :data:`BASE_VERSION`.

    A malformed envelope is treated as v1 rather than as an error: the only
    values that can appear here were written by this code, and a store that
    refuses to load because *one* record's version marker is a string is
    exactly the brittleness this module exists to remove.
    """
    raw = payload.get(SCHEMA_KEY, BASE_VERSION)
    if isinstance(raw, bool) or not isinstance(raw, int):
        return BASE_VERSION
    return raw


def _v1_to_v2(payload: dict) -> dict:
    """v1 -> v2: stop storing derived values.

    The only change v2 makes to the *shape* of a record. Everything else a v1
    record contains is still valid in v2 -- which is the point of an envelope:
    the version marks the format's semantics, not every field that happens to
    exist.
    """
    return {key: value for key, value in payload.items() if key not in DERIVED_FIELDS}


MIGRATIONS: dict[int, Callable[[dict], dict]] = {1: _v1_to_v2}
"""``MIGRATIONS[from]`` upgrades a record from ``from`` to ``from + 1``.

Kept as a registry rather than an if-chain so that adding v3 is one entry and
one test, and so the chain from any version to the current one is derived
instead of written out.
"""


def upgrade(payload: dict) -> dict:
    """Apply every migration from the payload's version up to the current one.

    Returns a payload **without** the envelope: the caller has consumed the
    version by acting on it, and the stores' own readers should not have to
    know the key exists.
    """
    version = declared_version(payload)
    if version > SCHEMA_VERSION:
        raise UnsupportedSchema(version)
    body = {key: value for key, value in payload.items() if key != SCHEMA_KEY}
    while version < SCHEMA_VERSION:
        migrate = MIGRATIONS.get(version)
        if migrate is None:  # pragma: no cover - defensive
            raise UnsupportedSchema(version)
        body = migrate(body)
        version += 1
    return body


def normalize(payload: dict) -> dict | None:
    """Upgrade a record for reading, or return ``None`` if it is from the future.

    ``None`` rather than an exception because this is called from the log
    reader, where one unusable record must not stop the store from loading.
    The caller counts and reports it; :class:`UnsupportedSchema` is raised
    directly by the callers that cannot proceed with a gap.
    """
    if declared_version(payload) > SCHEMA_VERSION:
        return None
    return upgrade(payload)


def stamp(payload: dict) -> dict:
    """Mark a payload as written by this build.

    Returns a copy: the caller's dict is often a dataclass view that something
    else is holding.
    """
    return {**payload, SCHEMA_KEY: SCHEMA_VERSION}


def needs_migration(payload: dict) -> bool:
    """True when reading this record from the current build changes it.

    Used by ``doctor --migrate`` to decide whether a rewrite would do anything
    at all, so a second run is an honest "nothing to do" rather than a
    rewrite that reports work it did not do.
    """
    version = declared_version(payload)
    if version > SCHEMA_VERSION:
        return False  # not ours to rewrite
    if version != SCHEMA_VERSION:
        return True
    try:
        body = upgrade(payload)
    except UnsupportedSchema:  # pragma: no cover - guarded above
        return False
    return {**body, SCHEMA_KEY: SCHEMA_VERSION} != payload
