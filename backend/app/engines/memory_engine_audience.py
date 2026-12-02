from __future__ import annotations
from app.db.event_store import EventType
import logging
from app.engines.memory_crystals import (
    _common_witnesses,
    _display_witnesses,
    _normalized_witnesses,
)


logger = logging.getLogger(__name__)


class MemoryEngineAudienceMixin:
    # ── NPC perspective filter (Camada 3) ──────────────────────────

    def _resolve_crystal_audiences(self, campaign_id: str) -> None:
        """Restore trusted policy metadata or verify legacy raw provenance, failing closed."""
        unresolved = [c for c in self._crystals.get(campaign_id, []) if not c.audience_resolved]
        if not unresolved:
            return
        for crystal in unresolved:
            crystal.witnessed_by = []
        try:
            persisted = self._store.get_by_type(campaign_id, EventType.MEMORY_CRYSTAL, limit=-1)
            trusted: dict[tuple, set[str]] = {}
            for event in persisted:
                payload = event.payload
                if payload.get("audience_policy") != self.AUDIENCE_POLICY:
                    continue
                key = (
                    payload.get("tier"), payload.get("summary"), payload.get("ai_content"),
                    payload.get("event_count"), payload.get("source_start_created_at"),
                    payload.get("source_end_created_at") or event.created_at,
                )
                audience = _normalized_witnesses(payload.get("witnessed_by"))
                trusted[key] = trusted[key] & audience if key in trusted else audience

            legacy = []
            for crystal in unresolved:
                key = (
                    crystal.tier.value, crystal.content, crystal.ai_content,
                    crystal.event_count, crystal.source_start_created_at, crystal.source_end_created_at,
                )
                if key in trusted:
                    crystal.witnessed_by = sorted(trusted[key])
                    crystal.audience_resolved = True
                else:
                    legacy.append(crystal)

            with_spans = [
                c for c in legacy
                if isinstance(c.source_start_created_at, str) and c.source_start_created_at
                and isinstance(c.source_end_created_at, str) and c.source_end_created_at
                and isinstance(c.event_count, int) and c.event_count > 0
                and c.source_start_created_at <= c.source_end_created_at
            ]
            if with_spans:
                raw_events = self._store.get_after(
                    campaign_id, limit=-1, event_types=list(self.CRYSTALLIZE_EVENT_TYPES),
                )
                for crystal in with_spans:
                    sources = [
                        event for event in raw_events
                        if crystal.source_start_created_at <= event.created_at <= crystal.source_end_created_at
                    ]
                    if (
                        len(sources) == crystal.event_count
                        and sources[0].created_at == crystal.source_start_created_at
                        and sources[-1].created_at == crystal.source_end_created_at
                    ):
                        crystal.witnessed_by = _common_witnesses(sources)
                        crystal.witnessed_names = _display_witnesses(sources, crystal.witnessed_by)
            for crystal in legacy:
                crystal.audience_resolved = True
        except Exception:
            logger.warning("Could not verify crystal audiences for campaign %s", campaign_id, exc_info=True)
