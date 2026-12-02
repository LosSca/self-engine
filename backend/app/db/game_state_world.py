"""World and campaign rows: save/list/delete worlds, read the state, bind a campaign, pause the clock."""
from __future__ import annotations

import json
import uuid
import logging
from typing import Any, Dict, List, Optional
from app.models.game import GameState, WorldDefinition
from app.db.game_state_support import (
    _now,
)

logger = logging.getLogger(__name__)


class GameStateWorldMixin:
    """Plain mixin; GameStateStore provides the connection and lock."""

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

    def set_clock_paused(self, campaign_id: str, paused: bool) -> bool:
        """Freeze or restart the world clock for an already-bound campaign.

        Pausing is a control flag, not a turn: the version column every writer
        compare-and-sets against stays untouched, and no snapshot is taken, so a
        paused campaign resumes at exactly the state it left. Returns False when
        the campaign has no bound world yet (nothing to pause).
        """
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT state_json FROM campaign_state WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchone()
            if row is None:
                return False
            state = GameState.model_validate_json(row["state_json"])
            if bool(state.clock_paused) == bool(paused):
                return True
            state.clock_paused = bool(paused)
            self._conn.execute(
                "UPDATE campaign_state SET state_json = ?, updated_at = ?"
                " WHERE campaign_id = ?",
                (state.model_dump_json(), _now(), campaign_id),
            )
            return True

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
