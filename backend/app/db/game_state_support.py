"""Module-level helpers, constants and the conflict error shared by the
game state store and its mixins.

The SQLite schema and the store class itself live in game_state_store; everything
here is stateless and can be imported without creating a store.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional
from app.models.game import GameState
from app.utils.time import utcnow


def _store_module():
    """Return the public store module lazily.

    Snapshot limits and a few helpers are read from ``app.db.game_state_store``
    at call time, so tests and callers can still patch them there.
    """
    from app.db import game_state_store

    return game_state_store


SCHEMA_VERSION = 5

def _worlds_disagree(snapshot_json: str, current_world_id: str) -> bool:
    """True when a stored snapshot described a different world than the live one."""
    try:
        payload = json.loads(snapshot_json)
    except (TypeError, ValueError):
        return False
    stored = payload.get("world_id")
    return bool(stored) and bool(current_world_id) and stored != current_world_id


#: Audit event types written by storage maintenance rather than by gameplay.
_HOUSEKEEPING_EVENTS = ("snapshot.pruned",)

#: Seconds a writer waits for another writer's transaction before giving up.
BUSY_TIMEOUT_SECONDS = 10.0

#: Snapshot retention. Every turn writes a full state copy (~13 KB for the
#: sample village), so keeping all of them grows without bound. The newest
#: SNAPSHOT_KEEP_RECENT versions are always kept (rollback needs them), the
#: oldest ones are always kept (they are the only record of the opening state),
#: and in between only every SNAPSHOT_KEEP_EVERY-th version survives.
SNAPSHOT_KEEP_RECENT = 20
SNAPSHOT_KEEP_OLDEST = 5
SNAPSHOT_KEEP_EVERY = 10

_IDX_REQUESTS = (
    "CREATE INDEX IF NOT EXISTS idx_action_requests_campaign "
    "ON action_requests(campaign_id, created_at)"
)
_IDX_EVENTS = (
    "CREATE INDEX IF NOT EXISTS idx_domain_events_campaign "
    "ON domain_events(campaign_id, created_at)"
)

_MIGRATIONS: Dict[int, List[str]] = {
    1: [
        "CREATE TABLE IF NOT EXISTS worlds ("
        "    world_id TEXT PRIMARY KEY,"
        "    scenario_id TEXT NOT NULL DEFAULT '',"
        "    name TEXT NOT NULL,"
        "    definition_json TEXT NOT NULL,"
        "    created_at TEXT NOT NULL"
        ")",
        "CREATE TABLE IF NOT EXISTS campaign_state ("
        "    campaign_id TEXT PRIMARY KEY,"
        "    world_id TEXT NOT NULL,"
        "    version INTEGER NOT NULL DEFAULT 1,"
        "    state_json TEXT NOT NULL,"
        "    updated_at TEXT NOT NULL"
        ")",
        "CREATE TABLE IF NOT EXISTS action_requests ("
        "    request_id TEXT PRIMARY KEY,"
        "    campaign_id TEXT NOT NULL,"
        "    request_json TEXT NOT NULL,"
        "    status TEXT NOT NULL,"
        "    result_json TEXT NOT NULL,"
        "    state_version INTEGER NOT NULL DEFAULT 0,"
        "    created_at TEXT NOT NULL"
        ")",
        "CREATE TABLE IF NOT EXISTS domain_events ("
        "    id TEXT PRIMARY KEY,"
        "    campaign_id TEXT NOT NULL,"
        "    request_id TEXT NOT NULL DEFAULT '',"
        "    event_type TEXT NOT NULL,"
        "    payload_json TEXT NOT NULL,"
        "    state_version INTEGER NOT NULL DEFAULT 0,"
        "    created_at TEXT NOT NULL"
        ")",
        _IDX_REQUESTS,
        _IDX_EVENTS,
    ],
    2: [
        "CREATE TABLE IF NOT EXISTS campaign_snapshots ("
        "    campaign_id TEXT NOT NULL,"
        "    version INTEGER NOT NULL,"
        "    request_id TEXT NOT NULL DEFAULT '',"
        "    state_json TEXT NOT NULL,"
        "    created_at TEXT NOT NULL,"
        "    PRIMARY KEY (campaign_id, version)"
        ")",
        "CREATE INDEX IF NOT EXISTS idx_campaign_snapshots_campaign "
        "ON campaign_snapshots(campaign_id, version)",
    ],
    # Phase 1 (agent runtime): one row per LLM call, keyed by role so the debug
    # panel can show who was asked what, for how long, and why it failed.
    3: [
        "CREATE TABLE IF NOT EXISTS agent_calls ("
        "    id TEXT PRIMARY KEY,"
        "    campaign_id TEXT NOT NULL DEFAULT '',"
        "    role TEXT NOT NULL,"
        "    task TEXT NOT NULL DEFAULT '',"
        "    provider TEXT NOT NULL DEFAULT '',"
        "    model TEXT NOT NULL DEFAULT '',"
        "    status TEXT NOT NULL,"
        "    degraded INTEGER NOT NULL DEFAULT 0,"
        "    input_tokens INTEGER NOT NULL DEFAULT 0,"
        "    output_tokens INTEGER NOT NULL DEFAULT 0,"
        "    elapsed_ms INTEGER NOT NULL DEFAULT 0,"
        "    error TEXT NOT NULL DEFAULT '',"
        "    created_at TEXT NOT NULL"
        ")",
        "CREATE INDEX IF NOT EXISTS idx_agent_calls_campaign "
        "ON agent_calls(campaign_id, created_at)",
    ],
    # Phase 3 (world evolution): every proposal a player interaction produces is
    # stored with its evidence, its normalized kind and the outcome of the
    # commit, so canon can always be traced back to who proposed it.
    4: [
        "CREATE TABLE IF NOT EXISTS evolution_proposals ("
        "    id TEXT PRIMARY KEY,"
        "    world_id TEXT NOT NULL DEFAULT '',"
        "    campaign_id TEXT NOT NULL DEFAULT '',"
        "    kind TEXT NOT NULL,"
        "    status TEXT NOT NULL,"
        "    origin TEXT NOT NULL DEFAULT '',"
        "    statement TEXT NOT NULL DEFAULT '',"
        "    confidence REAL NOT NULL DEFAULT 0,"
        "    source TEXT NOT NULL DEFAULT '',"
        "    observer TEXT NOT NULL DEFAULT '',"
        "    payload_json TEXT NOT NULL DEFAULT '{}',"
        "    evidence_json TEXT NOT NULL DEFAULT '[]',"
        "    warnings_json TEXT NOT NULL DEFAULT '[]',"
        "    error TEXT NOT NULL DEFAULT '',"
        "    result_json TEXT NOT NULL DEFAULT '{}',"
        "    created_at TEXT NOT NULL,"
        "    updated_at TEXT NOT NULL"
        ")",
        "CREATE INDEX IF NOT EXISTS idx_evolution_proposals_world "
        "ON evolution_proposals(world_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_evolution_proposals_campaign "
        "ON evolution_proposals(campaign_id, created_at)",
    ],
    # Hybrid World Simulation, Phase 2: things that have NOT happened yet.
    # A domain_events row is a fact; this table is an intention. It has to
    # survive a restart, because the world clock keeps running between two
    # turns and a scheduled shift, debt or patrol is still ahead of us.
    5: [
        "CREATE TABLE IF NOT EXISTS scheduled_events ("
        "    id TEXT PRIMARY KEY,"
        "    campaign_id TEXT NOT NULL,"
        "    due_abs_minute INTEGER NOT NULL,"
        "    priority INTEGER NOT NULL DEFAULT 100,"
        "    sequence_id INTEGER NOT NULL,"
        "    kind TEXT NOT NULL,"
        "    payload_json TEXT NOT NULL DEFAULT '{}',"
        "    status TEXT NOT NULL DEFAULT 'pending',"
        "    created_abs_minute INTEGER NOT NULL DEFAULT 0,"
        "    fired_at TEXT NOT NULL DEFAULT '',"
        "    created_at TEXT NOT NULL"
        ")",
        "CREATE INDEX IF NOT EXISTS idx_scheduled_due "
        "ON scheduled_events(campaign_id, status, due_abs_minute, priority, sequence_id)",
    ],
}

def _now() -> str:
    return utcnow().isoformat()


def _json_dump(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return "null"


def _json_load(raw: Any, fallback: Any) -> Any:
    try:
        return json.loads(raw or "")
    except (TypeError, ValueError):
        return fallback


#: Flat row column -> the name the same value has on a decoded proposal dict.
_COLUMN_ALIASES = {
    "payload": "payload_json",
    "evidence": "evidence_json",
    "warnings": "warnings_json",
    "result": "result_json",
}


def _proposal_row(proposal: Any) -> Dict[str, Any]:
    """Normalise a proposal object or dict into one flat row."""
    if isinstance(proposal, dict):
        data = dict(proposal)
    else:
        data = dict(getattr(proposal, "__dict__", {}) or {})
    stamp = _now()
    return {
        "id": str(data.get("id") or uuid.uuid4()),
        "world_id": str(data.get("world_id") or ""),
        "campaign_id": str(data.get("campaign_id") or ""),
        "kind": str(data.get("kind") or "unknown"),
        "status": str(data.get("status") or "pending"),
        "origin": str(data.get("origin") or ""),
        "statement": str(data.get("statement") or "")[:2000],
        "confidence": float(data.get("confidence") or 0.0),
        "source": str(data.get("source") or ""),
        "observer": str(data.get("observer") or ""),
        "payload_json": _json_dump(data.get("payload") or {}),
        "evidence_json": _json_dump(data.get("evidence") or []),
        "warnings_json": _json_dump(data.get("warnings") or []),
        "error": str(data.get("error") or "")[:2000],
        "result_json": _json_dump(data.get("result") or {}),
        "created_at": str(data.get("created_at") or stamp),
        "updated_at": stamp,
    }


def _proposal_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "world_id": row["world_id"],
        "campaign_id": row["campaign_id"],
        "kind": row["kind"],
        "status": row["status"],
        "origin": row["origin"],
        "statement": row["statement"],
        "confidence": row["confidence"],
        "source": row["source"],
        "observer": row["observer"],
        "payload": _json_load(row["payload_json"], {}),
        "evidence": _json_load(row["evidence_json"], []),
        "warnings": _json_load(row["warnings_json"], []),
        "error": row["error"],
        "result": _json_load(row["result_json"], {}),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class StateConflictError(RuntimeError):
    """The stored state moved on since the caller read it."""

    def __init__(self, campaign_id: str, expected_version: int, actual_version: int):
        self.campaign_id = campaign_id
        self.expected_version = expected_version
        self.actual_version = actual_version
        super().__init__(
            f"campaign '{campaign_id}' is at version {actual_version}, "
            f"expected {expected_version}"
        )


#: Long-term recap carried inside ``GameState.summary``: a bounded rolling log of
#: the turns that were narrated, one ``[Tn]`` line each.
RECAP_CHAR_BUDGET = 2000


def _expected_version(state: GameState, expected_version: Optional[int]) -> int:
    """The version a write must find in the row, for its compare-and-set.

    There is no unguarded write: a caller that does not name a base version is
    saying "I built this state on top of the row as it is now", so the state it
    hands in must be exactly one version ahead of what it read. Deriving that
    here keeps the write safe by default - a snapshot that has moved on since the
    caller read it is a conflict, not a silent overwrite.
    """
    if expected_version is not None:
        return int(expected_version)
    return max(int(state.version) - 1, 0)

def _append_bounded_recap(existing: str, line: str, budget: int = RECAP_CHAR_BUDGET) -> str:
    """Append one recap line, dropping the oldest lines to stay inside ``budget``.

    The recap is what the narrator is handed as "long-term memory", so it has to
    stay small and grow deterministically. Whole lines are dropped from the front;
    a single line longer than the budget is cut from its start, because the end of
    a sentence is what a reader needs, not its opening.
    """
    entry = (line or "").strip()
    if not entry:
        return existing or ""
    text = "\n".join(p for p in ((existing or "").strip(), entry) if p)
    if len(text) <= budget:
        return text
    lines = text.split("\n")
    while len(lines) > 1 and len("\n".join(lines)) > budget:
        lines.pop(0)
    text = "\n".join(lines)
    return text[-budget:] if len(text) > budget else text
