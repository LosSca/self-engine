"""Proposal inbox rows."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from app.db.game_state_support import (
    _json_dump,
    _proposal_row,
    _proposal_dict,
)

logger = logging.getLogger(__name__)


class GameStateProposalMixin:
    """Plain mixin; GameStateStore provides the connection and lock."""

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
