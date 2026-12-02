"""Read-only listings over events and requests."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional
from app.db.game_state_support import (
    _HOUSEKEEPING_EVENTS,
)


class GameStateQueryMixin:
    """Plain mixin; GameStateStore provides the connection and lock."""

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
