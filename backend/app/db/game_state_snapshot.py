"""Snapshots, rollbacks and the bounded recap/narrative history."""
from __future__ import annotations

import json
import uuid
import logging
from typing import Any, Dict, List, Optional
from app.models.game import GameState
from app.db.game_state_support import (
    _store_module,
    _now,
    _expected_version,
)

logger = logging.getLogger(__name__)


class GameStateSnapshotMixin:
    """Plain mixin; GameStateStore provides the connection and lock."""

    def prune_snapshots(self, campaign_id: str) -> int:
        """Drop low-value snapshots; keep every live state and the anchors.

        Called after a commit, inside the same transaction. Returns the number
        of rows deleted. Rollback and state-diff read snapshots, so the newest
        versions and version 0..keep_oldest-1 are never removed.
        """
        module = _store_module()
        keep_recent = int(module.SNAPSHOT_KEEP_RECENT)
        keep_oldest = int(module.SNAPSHOT_KEEP_OLDEST)
        keep_every = int(module.SNAPSHOT_KEEP_EVERY)
        rows = self._conn.execute(
            "SELECT version FROM campaign_snapshots"
            " WHERE campaign_id = ? ORDER BY version DESC",
            (campaign_id,),
        ).fetchall()
        versions = [int(row["version"]) for row in rows]
        if len(versions) <= keep_recent + keep_oldest:
            return 0
        keep = set(versions[:keep_recent])
        keep.update(v for v in versions if v < keep_oldest)
        oldest_kept = min(keep) if keep else 0
        for version in versions:
            if version in keep:
                continue
            if version > oldest_kept and version % keep_every == 0:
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
