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

The class is assembled from responsibility mixins (world/request/snapshot/
proposal/agent-call/schedule/query); this module keeps only schema, opening,
migration and closing.
"""
from __future__ import annotations

import os, sqlite3, threading
from app.db.game_state_support import (  # noqa: F401  (re-exported for existing callers)
    SCHEMA_VERSION,
    _worlds_disagree,
    _HOUSEKEEPING_EVENTS,
    BUSY_TIMEOUT_SECONDS,
    SNAPSHOT_KEEP_RECENT,
    SNAPSHOT_KEEP_OLDEST,
    SNAPSHOT_KEEP_EVERY,
    _IDX_REQUESTS,
    _IDX_EVENTS,
    _MIGRATIONS,
    _now,
    _json_dump,
    _json_load,
    _COLUMN_ALIASES,
    _proposal_row,
    _proposal_dict,
    StateConflictError,
    RECAP_CHAR_BUDGET,
    _expected_version,
    _append_bounded_recap,
)
from app.db.game_state_world import GameStateWorldMixin
from app.db.game_state_request import GameStateRequestMixin
from app.db.game_state_snapshot import GameStateSnapshotMixin
from app.db.game_state_proposal import GameStateProposalMixin
from app.db.game_state_agentcall import GameStateAgentCallMixin
from app.db.game_state_schedule import GameStateScheduleMixin
from app.db.game_state_query import GameStateQueryMixin


class GameStateStore(
    GameStateWorldMixin,
    GameStateRequestMixin,
    GameStateSnapshotMixin,
    GameStateProposalMixin,
    GameStateAgentCallMixin,
    GameStateScheduleMixin,
    GameStateQueryMixin,
):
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

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "GameStateStore":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
