"""Action requests and their applied state: record, replay, commit with optimistic locking."""
from __future__ import annotations

import json
import sqlite3
import uuid
import logging
from typing import Any, Dict, List, Optional
from app.models.game import GameState
from app.db.game_state_support import (
    _worlds_disagree,
    _now,
    StateConflictError,
    RECAP_CHAR_BUDGET,
    _expected_version,
    _store_module,
)

logger = logging.getLogger(__name__)


class GameStateRequestMixin:
    """Plain mixin; GameStateStore provides the connection and lock."""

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
                    state.summary = _store_module()._append_bounded_recap(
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
