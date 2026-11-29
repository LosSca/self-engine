"""SQLite persistence for world definitions, authoritative campaign state,
action requests and domain events.

Design notes (phase 1):
- SQLite owns the authoritative game state. Neo4j stays a knowledge layer and is
  never asked to hold the same state twice.
- The state snapshot, the request row and the domain events for one action are
  written inside a single transaction, so a crash cannot leave the state applied
  without its audit trail. A rejected or duplicate request writes only the
  request row.
- request_id is the primary key of action_requests, which makes the storage layer
  itself the last line of defence against repeated side effects.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.models.game import GameState, WorldDefinition
from app.utils.time import utcnow

logger = logging.getLogger(__name__)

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


class GameStateStore:
    """Thin, explicit SQLite store. No ORM, no hidden global state."""

    def __init__(self, db_path: str, *, migrate: bool = True):
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        # A concurrent writer waits instead of failing with "database is locked".
        self._conn = sqlite3.connect(db_path, timeout=BUSY_TIMEOUT_SECONDS, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        if migrate:
            self._migrate()

    # ------------------------------------------------------------------ schema
    def _get_schema_version(self) -> int:
        cursor = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version'"
        )
        if cursor.fetchone() is None:
            return 0
        row = self._conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        return int(row["v"]) if row and row["v"] is not None else 0

    def _migrate(self) -> None:
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "    version INTEGER PRIMARY KEY,"
                "    applied_at TEXT NOT NULL"
                ")"
            )
            current = self._get_schema_version()
            for version in sorted(_MIGRATIONS):
                if version <= current:
                    continue
                for statement in _MIGRATIONS[version]:
                    self._conn.execute(statement)
                self._conn.execute(
                    "INSERT OR REPLACE INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (version, _now()),
                )
            self._conn.commit()

    # ------------------------------------------------------------------ worlds
    def save_world(self, world: WorldDefinition) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO worlds (world_id, scenario_id, name, definition_json, created_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(world_id) DO UPDATE SET"
                "   scenario_id=excluded.scenario_id,"
                "   name=excluded.name,"
                "   definition_json=excluded.definition_json",
                (
                    world.world_id,
                    world.scenario_id or "",
                    world.name,
                    world.model_dump_json(),
                    _now(),
                ),
            )

    def delete_world(self, world_id: str) -> bool:
        """Remove a world definition; campaigns keep their own state rows.

        Campaigns bound to the deleted world are not cascade-deleted: their
        history and snapshots stay inspectable, and re-creating a world with the
        same id makes them playable again.
        """
        with self._lock, self._conn:
            cursor = self._conn.execute("DELETE FROM worlds WHERE world_id = ?", (world_id,))
            return cursor.rowcount > 0

    def get_world(self, world_id: str) -> Optional[WorldDefinition]:
        row = self._conn.execute(
            "SELECT definition_json FROM worlds WHERE world_id = ?", (world_id,)
        ).fetchone()
        if row is None:
            return None
        return WorldDefinition.model_validate_json(row["definition_json"])

    def list_worlds(self) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT world_id, scenario_id, name, created_at FROM worlds ORDER BY created_at"
        ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ state
    def get_state(self, campaign_id: str) -> Optional[GameState]:
        row = self._conn.execute(
            "SELECT version, state_json FROM campaign_state WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        if row is None:
            return None
        state = GameState.model_validate_json(row["state_json"])
        # The column is the value every writer compare-and-sets against, so it is
        # the truth for optimistic concurrency. A post-commit recap used to be
        # able to write stale JSON without touching this column (see
        # record_turn_outcome); trust the column and make any old drift visible
        # instead of silently returning a version that no writer can commit.
        db_version = int(row["version"])
        if state.version != db_version:
            logger.warning(
                "campaign %s: state_json says version=%s but column says %s;"
                " using the column",
                campaign_id,
                state.version,
                db_version,
            )
            state.version = db_version
        return state

    def bind_campaign(
        self,
        state: GameState,
        *,
        clear_history: bool = False,
        events: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Create or reset the campaign state (used when a world is bound).

        ``clear_history`` is for restoring a save over an existing campaign:
        the old request/event/snapshot timeline must not leak into the restored
        world. Exported domain events can be written back in the same
        transaction so the debug log survives the restore.
        """
        with self._lock, self._conn:
            if clear_history:
                self._conn.execute(
                    "DELETE FROM action_requests WHERE campaign_id = ?",
                    (state.campaign_id,),
                )
                self._conn.execute(
                    "DELETE FROM domain_events WHERE campaign_id = ?",
                    (state.campaign_id,),
                )
                self._conn.execute(
                    "DELETE FROM campaign_snapshots WHERE campaign_id = ?",
                    (state.campaign_id,),
                )
            self._conn.execute(
                "INSERT INTO campaign_state (campaign_id, world_id, version, state_json, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(campaign_id) DO UPDATE SET"
                "   world_id=excluded.world_id,"
                "   version=excluded.version,"
                "   state_json=excluded.state_json,"
                "   updated_at=excluded.updated_at",
                (
                    state.campaign_id,
                    state.world_id,
                    state.version,
                    state.model_dump_json(),
                    _now(),
                ),
            )
            self._insert_snapshot(state, request_id="")
            for event in events or []:
                if not isinstance(event, dict) or not event.get("event_type"):
                    continue
                try:
                    event_version = int(
                        event["state_version"]
                        if event.get("state_version") is not None
                        else state.version
                    )
                except (TypeError, ValueError):
                    event_version = state.version
                self._conn.execute(
                    "INSERT OR REPLACE INTO domain_events"
                    " (id, campaign_id, request_id, event_type, payload_json,"
                    "  state_version, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.get("id") or str(uuid.uuid4()),
                        state.campaign_id,
                        event.get("request_id") or "",
                        str(event["event_type"]),
                        json.dumps(event.get("payload") or {}, sort_keys=True),
                        event_version,
                        event.get("created_at") or _now(),
                    ),
                )

    # --------------------------------------------------------------- requests
    def get_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM action_requests WHERE request_id = ?", (request_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "request_id": row["request_id"],
            "campaign_id": row["campaign_id"],
            "request": json.loads(row["request_json"]),
            "status": row["status"],
            "result": json.loads(row["result_json"]),
            "state_version": row["state_version"],
            "created_at": row["created_at"],
        }

    def record_request(
        self,
        *,
        campaign_id: str,
        request_id: str,
        request_payload: Dict[str, Any],
        status: str,
        result_payload: Dict[str, Any],
        state_version: int,
    ) -> None:
        """Persist a request that changed no state (rejected / duplicate / error)."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO action_requests"
                " (request_id, campaign_id, request_json, status, result_json,"
                "  state_version, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    request_id,
                    campaign_id,
                    json.dumps(request_payload, sort_keys=True),
                    status,
                    json.dumps(result_payload, sort_keys=True),
                    state_version,
                    _now(),
                ),
            )

    def commit_action(
        self,
        *,
        campaign_id: str,
        request_id: str,
        request_payload: Dict[str, Any],
        status: str,
        result_payload: Dict[str, Any],
        state: GameState,
        events: List[Dict[str, Any]],
        expected_version: Optional[int] = None,
    ) -> None:
        """Commit the request row, the new state and the domain events atomically.

        The request row is inserted first: a duplicate request_id raises
        sqlite3.IntegrityError and the whole transaction (including the state
        update) rolls back.

        ``expected_version`` is the version the caller read before deciding the
        outcome. The state row is only updated if it still holds that version;
        otherwise StateConflictError is raised and the whole transaction (request
        row included) rolls back. Omitting it does not disable the guard: the
        base version is then derived from the new state (see
        ``_expected_version``).
        """
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO action_requests"
                " (request_id, campaign_id, request_json, status, result_json,"
                "  state_version, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    request_id,
                    campaign_id,
                    json.dumps(request_payload, sort_keys=True),
                    status,
                    json.dumps(result_payload, sort_keys=True),
                    state.version,
                    _now(),
                ),
            )
            # Compare-and-set: the row is only written when the caller's
            # base version still matches, so a slower concurrent request cannot
            # silently overwrite a faster one (lost update).
            updated = self._conn.execute(
                "UPDATE campaign_state SET version = ?, state_json = ?, updated_at = ?"
                " WHERE campaign_id = ? AND version = ?",
                (
                    state.version,
                    state.model_dump_json(),
                    _now(),
                    campaign_id,
                    _expected_version(state, expected_version),
                ),
            )
            if updated.rowcount == 0:
                self._raise_missing_or_conflict(campaign_id, expected_version)
            self._insert_snapshot(state, request_id=request_id)
            self.prune_snapshots(campaign_id)
            for event in events:
                self._conn.execute(
                    "INSERT INTO domain_events"
                    " (id, campaign_id, request_id, event_type, payload_json,"
                    "  state_version, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.get("id") or str(uuid.uuid4()),
                        campaign_id,
                        request_id,
                        event["event_type"],
                        json.dumps(event.get("payload", {}), sort_keys=True),
                        event.get("state_version", state.version),
                        event.get("created_at") or _now(),
                    ),
                )

    def record_turn_outcome(
        self,
        campaign_id: str,
        request_id: str,
        events: List[Dict[str, Any]],
        recap: Optional[str] = None,
    ) -> bool:
        """Record what happened after a turn was committed, in one write.

        Two things are only known once the turn is durable: the prose (and so the
        one-line recap that quotes it) and whether the narrator succeeded. Both are
        presentation, so neither may bump ``version`` or ``turn``: a turn is
        whatever the rules decided, and a narrator waking up late does not get to
        change the count or create one.

        ``events`` are appended against the committed version. They are written at
        most once per ``(request_id, event_type)`` so a repeated call - after a
        crash, a retry, or a duplicate request - cannot duplicate the record.

        Returns True when anything was written.
        """
        text = (recap or "").strip()
        if not text and not events:
            return False
        written = False
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT version, state_json FROM campaign_state WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchone()
            if row is None:
                return False
            version = int(row["version"])
            if text:
                # The recap must not overwrite a turn that committed between the
                # SELECT above and this UPDATE: that is a lost update of the
                # whole state (turn, flags, inventory), not just a missing line
                # of prose. Retry against the newest version; if writers keep
                # winning, drop the recap rather than clobber their state.
                for _ in range(3):
                    state = GameState.model_validate_json(row["state_json"])
                    state.summary = _append_bounded_recap(
                        state.summary, text, RECAP_CHAR_BUDGET
                    )
                    updated = self._conn.execute(
                        "UPDATE campaign_state SET state_json = ?, updated_at = ?"
                        " WHERE campaign_id = ? AND version = ?",
                        (state.model_dump_json(), _now(), campaign_id, version),
                    )
                    if updated.rowcount:
                        written = True
                        break
                    # Drop the failed statement's transaction before re-reading,
                    # otherwise SQLite keeps the snapshot taken at the UPDATE and
                    # every retry sees the same stale version.
                    self._conn.rollback()
                    row = self._conn.execute(
                        "SELECT version, state_json FROM campaign_state"
                        " WHERE campaign_id = ?",
                        (campaign_id,),
                    ).fetchone()
                    if row is None:
                        return False
                    version = int(row["version"])
                else:
                    logger.error(
                        "campaign %s: recap dropped after 3 version conflicts",
                        campaign_id,
                    )
            for event in events:
                event_type = str(event.get("event_type") or "")
                if not event_type:
                    continue
                seen = self._conn.execute(
                    "SELECT 1 FROM domain_events WHERE request_id = ? AND event_type = ?",
                    (request_id, event_type),
                ).fetchone()
                if seen is not None:
                    continue
                self._conn.execute(
                    "INSERT INTO domain_events"
                    " (id, campaign_id, request_id, event_type, payload_json,"
                    "  state_version, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.get("id") or str(uuid.uuid4()),
                        campaign_id,
                        request_id,
                        event_type,
                        json.dumps(event.get("payload", {}), sort_keys=True),
                        # A post-commit record belongs to the version it was written at.
                        # Callers that stamped their own (pre-commit) version would
                        # hide these rows from a projector filtering the current one.
                        version,
                        event.get("created_at") or _now(),
                    ),
                )
                written = True
        return written

    def _raise_missing_or_conflict(self, campaign_id: str, expected: Optional[int]) -> None:
        row = self._conn.execute(
            "SELECT version FROM campaign_state WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        if row is None:
            raise ValueError(
                f"campaign '{campaign_id}' has no bound state; bind a world first"
            )
        raise StateConflictError(
            campaign_id,
            expected_version=expected if expected is not None else -1,
            actual_version=int(row["version"]),
        )

    def _history_belongs_to_another_world(
        self, campaign_id: str, versions: List[int]
    ) -> bool:
        """A rebound or locally re-edited world must not lose its old history."""
        current = self._conn.execute(
            "SELECT world_id, state_json FROM campaign_state WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        if current is None:
            return False
        current_world_id = current["world_id"] or ""
        if not current_world_id:
            return False
        anchor = self._conn.execute(
            "SELECT state_json FROM campaign_snapshots"
            " WHERE campaign_id = ? AND version = 0",
            (campaign_id,),
        ).fetchone()
        if anchor is not None:
            # Version 0 is always kept, so it is the authority on which world
            # this history describes.
            return _worlds_disagree(anchor["state_json"], current_world_id)
        try:
            live_world_id = json.loads(current["state_json"]).get("world_id") or ""
        except (TypeError, ValueError):
            return False
        return bool(live_world_id) and live_world_id != current_world_id

    def prune_snapshots(self, campaign_id: str) -> int:
        """Drop low-value snapshots; keep every live state and the anchors.

        Called after a commit, inside the same transaction. Returns the number
        of rows deleted. Rollback and state-diff read snapshots, so the newest
        versions and version 0..SNAPSHOT_KEEP_OLDEST-1 are never removed.
        """
        rows = self._conn.execute(
            "SELECT version FROM campaign_snapshots"
            " WHERE campaign_id = ? ORDER BY version DESC",
            (campaign_id,),
        ).fetchall()
        versions = [int(row["version"]) for row in rows]
        if len(versions) <= SNAPSHOT_KEEP_RECENT + SNAPSHOT_KEEP_OLDEST:
            return 0
        keep = set(versions[:SNAPSHOT_KEEP_RECENT])
        keep.update(v for v in versions if v < SNAPSHOT_KEEP_OLDEST)
        oldest_kept = min(keep) if keep else 0
        for version in versions:
            if version in keep:
                continue
            if version > oldest_kept and version % SNAPSHOT_KEEP_EVERY == 0:
                keep.add(version)
        dropped = [v for v in versions if v not in keep]
        if not dropped:
            return 0
        if self._history_belongs_to_another_world(campaign_id, versions):
            # A local edit or a rebind changed the world under this campaign.
            # Keep the past readable instead of rewriting it.
            logger.warning(
                "campaign %s: snapshots describe a different world; keeping %d rows",
                campaign_id,
                len(versions),
            )
            return 0
        self._conn.executemany(
            "DELETE FROM campaign_snapshots WHERE campaign_id = ? AND version = ?",
            [(campaign_id, version) for version in dropped],
        )
        for version in dropped:
            self._conn.execute(
                "INSERT INTO domain_events"
                " (id, campaign_id, request_id, event_type, payload_json,"
                "  state_version, created_at)"
                " VALUES (?, ?, '', 'snapshot.pruned', ?, ?, ?)",
                (
                    str(uuid.uuid4()),
                    campaign_id,
                    json.dumps({"version": version}, sort_keys=True),
                    version,
                    _now(),
                ),
            )
        return len(dropped)

    # ------------------------------------------------------------- snapshots
    def _insert_snapshot(
        self, state: GameState, request_id: str = "", created_at: Optional[str] = None
    ) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO campaign_snapshots"
            " (campaign_id, version, request_id, state_json, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                state.campaign_id,
                state.version,
                request_id,
                state.model_dump_json(),
                created_at or _now(),
            ),
        )

    # ------------------------------------------------------ evolution proposals
    def record_proposal(self, proposal: Any) -> Dict[str, Any]:
        """Append or update one world-evolution proposal.

        Proposals are the audit trail of *decisions*, not game state: they are
        written in their own transaction, and a failure is logged rather than
        raised, because losing an audit row must never lose a turn. The row is
        keyed by the proposal id, so a proposal moves through
        pending -> committed/auto_committed/rejected in place.
        """
        record = _proposal_row(proposal)
        existing = self.get_proposal(record["id"])
        if existing is not None:
            # A status change carries only the status: merge it onto what was
            # already stored instead of blanking the fields it did not repeat.
            merged = dict(existing)
            merged["status"] = record["status"]
            if record["error"]:
                merged["error"] = record["error"]
            # A dict decoded from the table already holds decoded values, so
            # only the columns need keeping. A dataclass carries raw values,
            # and only the fields the caller actually set may overwrite.
            stored = isinstance(proposal, dict)
            attributes = getattr(proposal, "__dict__", {}) or {}
            if stored or "confidence" in attributes:
                merged["confidence"] = proposal.get("confidence") if stored else attributes["confidence"]
            for column in ("payload", "evidence", "warnings", "result"):
                if stored or column in attributes:
                    value = proposal.get(column) if stored else attributes[column]
                    merged[column] = value if value is not None else merged.get(column)
            record.update(
                {
                    "payload_json": _json_dump(merged["payload"]),
                    "evidence_json": _json_dump(merged["evidence"]),
                    "warnings_json": _json_dump(merged["warnings"]),
                    "result_json": _json_dump(merged["result"]),
                    "error": merged["error"],
                    "status": merged["status"],
                    "confidence": merged["confidence"],
                    "created_at": merged["created_at"],
                }
            )
        try:
            with self._lock, self._conn:
                self._conn.execute(
                    "INSERT INTO evolution_proposals (id, world_id, campaign_id,"
                    " kind, status, origin, statement, confidence, source, observer,"
                    " payload_json, evidence_json, warnings_json, error, result_json,"
                    " created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(id) DO UPDATE SET status=excluded.status,"
                    " payload_json=excluded.payload_json,"
                    " warnings_json=excluded.warnings_json,"
                    " error=excluded.error, result_json=excluded.result_json,"
                    " confidence=excluded.confidence, updated_at=excluded.updated_at",
                    (
                        record["id"],
                        record["world_id"],
                        record["campaign_id"],
                        record["kind"],
                        record["status"],
                        record["origin"],
                        record["statement"],
                        record["confidence"],
                        record["source"],
                        record["observer"],
                        record["payload_json"],
                        record["evidence_json"],
                        record["warnings_json"],
                        record["error"],
                        record["result_json"],
                        record["created_at"],
                        record["updated_at"],
                    ),
                )
        except Exception:  # noqa: BLE001 - the audit trail is best effort
            logger.warning("failed to record proposal %s", record["id"], exc_info=True)
        return record

    def get_proposal(self, proposal_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM evolution_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
        return _proposal_dict(row) if row else None

    def list_proposals(
        self,
        *,
        world_id: str = "",
        campaign_id: str = "",
        status: str = "",
        kind: str = "",
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Newest first. Every filter is optional; an unknown filter matches none."""
        clauses: List[str] = []
        args: List[Any] = []
        for column, value in (
            ("world_id", world_id),
            ("campaign_id", campaign_id),
            ("status", status),
            ("kind", kind),
        ):
            if value:
                clauses.append(f"{column} = ?")
                args.append(value)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        args.append(max(1, min(int(limit or 100), 500)))
        rows = self._conn.execute(
            f"SELECT * FROM evolution_proposals{where} ORDER BY created_at DESC, id DESC LIMIT ?",
            tuple(args),
        ).fetchall()
        return [_proposal_dict(row) for row in rows]

    # ------------------------------------------------------------ agent calls
    def record_agent_call(
        self,
        *,
        role: str,
        task: str = "",
        provider: str = "",
        model: str = "",
        status: str = "ok",
        degraded: bool = False,
        input_tokens: int = 0,
        output_tokens: int = 0,
        elapsed_ms: int = 0,
        error: str = "",
        campaign_id: str = "",
        **extra: Any,
    ) -> Dict[str, Any]:
        """Append one agent call record (debug/observability only).

        This never participates in a game transaction: a failed insert is
        logged and swallowed so observability can never fail a turn. Unknown
        keywords are accepted and ignored for the same reason - a caller adding
        a field must not be able to fail a game turn over telemetry.
        """
        if extra:
            logger.debug("ignoring unknown agent call fields: %s", sorted(extra))
        record = {
            "id": str(uuid.uuid4()),
            "campaign_id": campaign_id or "",
            "role": role,
            "task": task or "",
            "provider": provider or "",
            "model": model or "",
            "status": status,
            "degraded": 1 if degraded else 0,
            "input_tokens": int(input_tokens or 0),
            "output_tokens": int(output_tokens or 0),
            "elapsed_ms": int(elapsed_ms or 0),
            "error": (error or "")[:2000],
            "created_at": _now(),
        }
        try:
            with self._lock, self._conn:
                self._conn.execute(
                    "INSERT INTO agent_calls (id, campaign_id, role, task, provider,"
                    " model, status, degraded, input_tokens, output_tokens,"
                    " elapsed_ms, error, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        record["id"],
                        record["campaign_id"],
                        record["role"],
                        record["task"],
                        record["provider"],
                        record["model"],
                        record["status"],
                        record["degraded"],
                        record["input_tokens"],
                        record["output_tokens"],
                        record["elapsed_ms"],
                        record["error"],
                        record["created_at"],
                    ),
                )
        except Exception:  # noqa: BLE001 - observability is best effort
            logger.warning("failed to record agent call for role %s", role, exc_info=True)
        return record

    def list_agent_calls(
        self, campaign_id: str = "", limit: int = 100, role: str = ""
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if campaign_id:
            clauses.append("campaign_id = ?")
            params.append(campaign_id)
        if role:
            clauses.append("role = ?")
            params.append(role)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            "SELECT * FROM agent_calls" + where + " ORDER BY created_at DESC LIMIT ?",
            (*params, int(limit)),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "campaign_id": row["campaign_id"],
                "role": row["role"],
                "task": row["task"],
                "provider": row["provider"],
                "model": row["model"],
                "status": row["status"],
                "degraded": bool(row["degraded"]),
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "elapsed_ms": row["elapsed_ms"],
                "error": row["error"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def list_snapshots(self, campaign_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT version, request_id, created_at, LENGTH(state_json) AS bytes"
            " FROM campaign_snapshots"
            " WHERE campaign_id = ? ORDER BY version DESC LIMIT ?",
            (campaign_id, limit),
        ).fetchall()
        entries: List[Dict[str, Any]] = []
        stored_bytes = 0
        for row in rows:
            size = int(row["bytes"] or 0)
            stored_bytes += size
            entries.append(
                {
                    "version": row["version"],
                    "request_id": row["request_id"],
                    "created_at": row["created_at"],
                    "bytes": size,
                    "stored_bytes": stored_bytes,
                }
            )
        return entries

    def snapshot_stats(self, campaign_id: str) -> Dict[str, Any]:
        """How many snapshots a campaign keeps and what one copy costs."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS count, COALESCE(SUM(LENGTH(state_json)), 0) AS bytes"
            " FROM campaign_snapshots WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        count = int(row["count"] or 0)
        total = int(row["bytes"] or 0)
        return {
            "campaign_id": campaign_id,
            "count": count,
            "total_bytes": total,
            "average_bytes": (total // count) if count else 0,
        }

    def get_snapshot(self, campaign_id: str, version: int) -> Optional[GameState]:
        row = self._conn.execute(
            "SELECT state_json FROM campaign_snapshots"
            " WHERE campaign_id = ? AND version = ?",
            (campaign_id, version),
        ).fetchone()
        if row is None:
            return None
        return GameState.model_validate_json(row["state_json"])

    def commit_rollback(
        self,
        *,
        campaign_id: str,
        state: GameState,
        events: List[Dict[str, Any]],
        request_id: str = "",
        expected_version: Optional[int] = None,
    ) -> None:
        """Write a restored state as a brand-new version (history stays intact).

        ``expected_version`` is the version the caller read before building the
        restored state. The write only lands if the row still holds that version -
        two rollbacks racing each other used to overwrite one another silently,
        because this path had no compare-and-set at all. Omitting it derives the
        base from the restored state, so the guard is always in place.
        """
        with self._lock, self._conn:
            updated = self._conn.execute(
                "UPDATE campaign_state SET version = ?, state_json = ?, updated_at = ?"
                " WHERE campaign_id = ? AND version = ?",
                (
                    state.version,
                    state.model_dump_json(),
                    _now(),
                    campaign_id,
                    _expected_version(state, expected_version),
                ),
            )
            if updated.rowcount == 0:
                self._raise_missing_or_conflict(campaign_id, expected_version)
            self._insert_snapshot(state, request_id=request_id)
            for event in events:
                self._conn.execute(
                    "INSERT INTO domain_events"
                    " (id, campaign_id, request_id, event_type, payload_json,"
                    "  state_version, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.get("id") or str(uuid.uuid4()),
                        campaign_id,
                        request_id,
                        event["event_type"],
                        json.dumps(event.get("payload", {}), sort_keys=True),
                        event.get("state_version", state.version),
                        event.get("created_at") or _now(),
                    ),
                )

    def narrator_prose(self, request_id: str) -> str:
        """The prose this request's narration left in the event stream.

        A request row stores the result as it was before narration ran, because
        the prose may only be written once the turn is durable. A duplicate
        request replays that row, so without this lookup it would answer with an
        empty scene; the narrator.response event is where the text actually
        lives.
        """
        row = self._conn.execute(
            "SELECT payload_json FROM domain_events"
            " WHERE request_id = ? AND event_type = 'narrator.response'"
            " ORDER BY rowid DESC LIMIT 1",
            (str(request_id),),
        ).fetchone()
        if row is None:
            return ""
        try:
            payload = json.loads(row[0] or "{}")
        except (TypeError, ValueError):
            return ""
        text = payload.get("text") if isinstance(payload, dict) else ""
        return text if isinstance(text, str) else ""

    def narrative_history(
        self, campaign_id: str, limit: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Project durable requests and prose once per turn, oldest first.

        ``limit`` counts recent requests, including rejections, not domain events.
        This view never reads legacy mirrors or changes stored records.
        """
        rows = self._conn.execute(
            "SELECT r.request_id, r.request_json, r.result_json, r.created_at,"
            " (SELECT e.payload_json FROM domain_events e"
            "  WHERE e.campaign_id = r.campaign_id AND e.request_id = r.request_id"
            "  AND e.event_type = 'narrator.response' ORDER BY e.rowid DESC LIMIT 1) AS prose"
            " FROM action_requests r WHERE r.campaign_id = ?"
            " AND r.status IN ('applied', 'rejected') ORDER BY r.rowid DESC LIMIT ?",
            (campaign_id, -1 if limit is None else max(0, limit)),
        ).fetchall()

        def object_payload(raw):
            try:
                value = json.loads(raw or "{}")
            except (TypeError, ValueError):
                return {}
            return value if isinstance(value, dict) else {}

        def text_value(value):
            return value if isinstance(value, str) and value.strip() else ""

        records: List[Dict[str, Any]] = []
        for row in reversed(rows):
            request = object_payload(row["request_json"])
            result = object_payload(row["result_json"])
            params = request.get("params")
            params = params if isinstance(params, dict) else {}
            player = text_value(params.get("text")) or text_value(request.get("text"))
            if not player:
                player = " ".join(filter(None, (
                    text_value(request.get("action")),
                    text_value(request.get("target_id")) or text_value(params.get("action_id")),
                )))
            narrative = result.get("narrative")
            narrative = narrative if isinstance(narrative, dict) else {}
            prose = text_value(object_payload(row["prose"]).get("text"))
            if not prose and narrative.get("status") == "ok":
                prose = text_value(narrative.get("text"))
            prose = prose or text_value(result.get("message"))
            for kind, text in (("PLAYER_ACTION", player), ("NARRATOR_RESPONSE", prose)):
                if text:
                    records.append({
                        "campaign_id": campaign_id, "request_id": row["request_id"],
                        "event_type": kind, "payload": {"text": text},
                        "created_at": row["created_at"],
                    })
        return records

    # ---------------------------------------------------------------- events
    def list_events(
        self, campaign_id: str, limit: int = 50, after_version: int = 0
    ) -> List[Dict[str, Any]]:
        housekeeping = ", ".join(f"'{name}'" for name in _HOUSEKEEPING_EVENTS)
        rows = self._conn.execute(
            "SELECT * FROM domain_events"
            " WHERE campaign_id = ? AND state_version > ?"
            f" AND event_type NOT IN ({housekeeping})"
            " ORDER BY rowid ASC LIMIT ?",
            (campaign_id, after_version, limit),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "campaign_id": row["campaign_id"],
                "request_id": row["request_id"],
                "event_type": row["event_type"],
                "payload": json.loads(row["payload_json"]),
                "state_version": row["state_version"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def list_domain_events(
        self,
        campaign_id: str,
        *,
        event_type_prefix: str = "",
        limit: int = 100,
        after_version: int = 0,
    ) -> List[Dict[str, Any]]:
        """Most recent first, optionally filtered by an event_type prefix.

        `list_events` is the forward (replay) view used by clients that poll
        incrementally; history screens and debug consoles want the newest rows
        instead, which is what `LIMIT` should mean here.
        """
        sql = (
            "SELECT * FROM domain_events"
            " WHERE campaign_id = ? AND state_version > ?"
        )
        params: List[Any] = [campaign_id, after_version]
        if event_type_prefix:
            sql += " AND event_type LIKE ?"
            params.append(event_type_prefix.replace("%", "") + "%")
        sql += " ORDER BY rowid DESC LIMIT ?"
        params.append(int(limit))
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [
            {
                "id": row["id"],
                "campaign_id": row["campaign_id"],
                "request_id": row["request_id"],
                "event_type": row["event_type"],
                "payload": json.loads(row["payload_json"]),
                "state_version": row["state_version"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------ scheduled events
    #
    # A scheduled event is an intention, not a fact. The row lives here (not in
    # the state document) because it must outlive the process: the world clock
    # keeps moving between two turns, and a shift that starts at 18:00 is still
    # ahead of us after a restart.

    def schedule_event(
        self,
        campaign_id: str,
        *,
        due_abs_minute: int,
        kind: str,
        payload: Optional[Dict[str, Any]] = None,
        priority: int = 100,
        created_abs_minute: int = 0,
        event_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Queue one future event. Ordering is (due, priority, sequence_id).

        `sequence_id` is handed out monotonically per table, so two events that
        come due on the same minute run in the order they were scheduled - which
        is what makes a scenario replayable.
        """
        event_id = event_id or str(uuid.uuid4())
        stamp = _now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(sequence_id), 0) AS s FROM scheduled_events"
            ).fetchone()
            sequence_id = int(row["s"] if row is not None else 0) + 1
            self._conn.execute(
                "INSERT INTO scheduled_events (id, campaign_id, due_abs_minute, priority,"
                " sequence_id, kind, payload_json, status, created_abs_minute,"
                " fired_at, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, '', ?)",
                (
                    event_id,
                    campaign_id,
                    int(due_abs_minute),
                    int(priority),
                    sequence_id,
                    kind,
                    _json_dump(payload or {}),
                    int(created_abs_minute),
                    stamp,
                ),
            )
        return {
            "id": event_id,
            "campaign_id": campaign_id,
            "due_abs_minute": int(due_abs_minute),
            "priority": int(priority),
            "sequence_id": sequence_id,
            "kind": kind,
            "payload": dict(payload or {}),
            "status": "pending",
            "created_abs_minute": int(created_abs_minute),
            "fired_at": "",
            "created_at": stamp,
        }

    @staticmethod
    def _scheduled_row(row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "campaign_id": row["campaign_id"],
            "due_abs_minute": int(row["due_abs_minute"]),
            "priority": int(row["priority"]),
            "sequence_id": int(row["sequence_id"]),
            "kind": row["kind"],
            "payload": json.loads(row["payload_json"] or "{}"),
            "status": row["status"],
            "created_abs_minute": int(row["created_abs_minute"]),
            "fired_at": row["fired_at"],
            "created_at": row["created_at"],
        }

    def due_events(
        self, campaign_id: str, until_abs_minute: int, limit: int = 100
    ) -> List[Dict[str, Any]]:
        """Pending events due at or before `until_abs_minute`, in causality order."""
        rows = self._conn.execute(
            "SELECT * FROM scheduled_events"
            " WHERE campaign_id = ? AND status = 'pending' AND due_abs_minute <= ?"
            " ORDER BY due_abs_minute, priority, sequence_id LIMIT ?",
            (campaign_id, int(until_abs_minute), int(limit)),
        ).fetchall()
        return [self._scheduled_row(row) for row in rows]

    def next_due_minute(
        self, campaign_id: str, after: Optional[int] = None
    ) -> Optional[int]:
        """Absolute minute of the earliest pending event, or None.

        `after` excludes everything at or before that minute, which is how the
        scheduler asks what comes next from here without re-reading the event
        it is standing on.
        """
        if after is None:
            row = self._conn.execute(
                "SELECT MIN(due_abs_minute) AS m FROM scheduled_events"
                " WHERE campaign_id = ? AND status = 'pending'",
                (campaign_id,),
            ).fetchone()
            if row is None or row["m"] is None:
                return None
            return int(row["m"])
        row = self._conn.execute(
            "SELECT MIN(due_abs_minute) AS m FROM scheduled_events"
            " WHERE campaign_id = ? AND status = 'pending'"
            " AND due_abs_minute > ?",
            (campaign_id, int(after)),
        ).fetchone()
        if row is None or row["m"] is None:
            return None
        return int(row["m"])

    def mark_event_fired(self, event_id: str) -> bool:
        """pending -> fired. Returns False when it was already resolved.

        The status guard is the concurrency protection: two workers that both
        see the same due row can call this, and only one gets True.
        """
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE scheduled_events SET status = 'fired', fired_at = ?"
                " WHERE id = ? AND status = 'pending'",
                (_now(), event_id),
            )
            return cursor.rowcount == 1

    def cancel_event(self, event_id: str) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE scheduled_events SET status = 'cancelled'"
                " WHERE id = ? AND status = 'pending'",
                (event_id,),
            )
            return cursor.rowcount == 1

    def reschedule_event(self, event_id: str, due_abs_minute: int) -> bool:
        """Move a pending event. A new `sequence_id` puts it behind its new peers."""
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(sequence_id), 0) AS s FROM scheduled_events"
            ).fetchone()
            sequence_id = int(row["s"] if row is not None else 0) + 1
            cursor = self._conn.execute(
                "UPDATE scheduled_events SET due_abs_minute = ?, sequence_id = ?"
                " WHERE id = ? AND status = 'pending'",
                (int(due_abs_minute), sequence_id, event_id),
            )
            return cursor.rowcount == 1

    def list_scheduled_events(
        self, campaign_id: str, status: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM scheduled_events WHERE campaign_id = ?"
        params: List[Any] = [campaign_id]
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY due_abs_minute, priority, sequence_id"
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [self._scheduled_row(row) for row in rows]

    def has_pending_event(self, campaign_id: str, kind: str) -> bool:
        """Whether the same kind of upcoming event is already queued.

        Recurring schedules (an NPC's work shift, a patrol) are re-planned every
        cycle; without this the table would grow one copy per turn.
        """
        row = self._conn.execute(
            "SELECT 1 FROM scheduled_events"
            " WHERE campaign_id = ? AND kind = ? AND status = 'pending' LIMIT 1",
            (campaign_id, kind),
        ).fetchone()
        return row is not None

    def commit_simulation_tick(
        self,
        *,
        campaign_id: str,
        request_id: str,
        request_payload: Dict[str, Any],
        result_payload: Dict[str, Any],
        state: GameState,
        events: List[Dict[str, Any]],
        fired_event_ids: List[str],
        expected_version: Optional[int] = None,
    ) -> None:
        """Commit a world-clock advance together with the events it fired.

        Same transaction and the same compare-and-set as `commit_action`, plus
        marking the due scheduled events as fired. A crash between "state
        advanced" and "events marked" would re-fire them on the next tick, so
        they must move together or not at all.
        """
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO action_requests"
                " (request_id, campaign_id, request_json, status, result_json,"
                "  state_version, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    request_id,
                    campaign_id,
                    json.dumps(request_payload, sort_keys=True),
                    "applied",
                    json.dumps(result_payload, sort_keys=True),
                    state.version,
                    _now(),
                ),
            )
            updated = self._conn.execute(
                "UPDATE campaign_state SET version = ?, state_json = ?, updated_at = ?"
                " WHERE campaign_id = ? AND version = ?",
                (
                    state.version,
                    state.model_dump_json(),
                    _now(),
                    campaign_id,
                    _expected_version(state, expected_version),
                ),
            )
            if updated.rowcount == 0:
                self._raise_missing_or_conflict(campaign_id, expected_version)
            self._insert_snapshot(state, request_id=request_id)
            self.prune_snapshots(campaign_id)
            for event in events:
                self._conn.execute(
                    "INSERT INTO domain_events"
                    " (id, campaign_id, request_id, event_type, payload_json,"
                    "  state_version, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.get("id") or str(uuid.uuid4()),
                        campaign_id,
                        request_id,
                        event["event_type"],
                        json.dumps(event.get("payload", {}), sort_keys=True),
                        event.get("state_version", state.version),
                        event.get("created_at") or _now(),
                    ),
                )
            stamp = _now()
            for event_id in fired_event_ids:
                self._conn.execute(
                    "UPDATE scheduled_events SET status = 'fired', fired_at = ?"
                    " WHERE id = ? AND status = 'pending'",
                    (stamp, event_id),
                )

    def list_requests(
        self, campaign_id: str, limit: int = 50, after_version: int = 0
    ) -> List[Dict[str, Any]]:
        """Newest first: what each turn was asked to do and what came back.

        This is the index a debug console needs before fetching one turn by
        `request_id`: it covers applied, rejected and duplicate turns alike,
        because every one of them is recorded here.
        """
        rows = self._conn.execute(
            "SELECT request_id, campaign_id, status, state_version, created_at"
            " FROM action_requests WHERE campaign_id = ? AND state_version > ?"
            " ORDER BY rowid DESC LIMIT ?",
            (campaign_id, after_version, int(limit)),
        ).fetchall()
        return [
            {
                "request_id": row["request_id"],
                "campaign_id": row["campaign_id"],
                "status": row["status"],
                "state_version": row["state_version"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def get_action_request_result(
        self, campaign_id: str, request_id: str
    ) -> Optional[Dict[str, Any]]:
        row = self.get_request(request_id)
        if row is not None and row["campaign_id"] != campaign_id:
            return None
        return row

    # ------------------------------------------------------------------ close
    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "GameStateStore":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()