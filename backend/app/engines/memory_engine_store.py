from __future__ import annotations
import json
from app.db.event_store import Event, EventType
from app.engines.memory_consolidation import theme_keywords
import logging
from app.engines.memory_crystals import (
    TIER_CONFIDENCE,
    CrystalTier,
    MemoryCrystal,
    derive_memory_id,
)


logger = logging.getLogger(__name__)


class MemoryEngineStoreMixin:
    def load_crystals(self, campaign_id: str) -> list[MemoryCrystal]:
        """Rebuild the crystal pyramid from the MEMORY_CRYSTAL event log.

        The event log is the source and the engine is the projection, so a
        panel read, a restarted server and a test all see the same crystals.
        Consumed state is inferred from the merge records each crystal carries,
        falling back to the positional rule for saves written before merges were
        recorded.
        """
        persisted = self._store.get_by_type(campaign_id, EventType.MEMORY_CRYSTAL, limit=-1)
        crystals: list[MemoryCrystal] = []
        for event in persisted:
            payload = event.payload
            try:
                tier_name = payload.get("tier", "SHORT")
                # Crystals from before the pyramid system read as MEDIUM, the
                # closest tier that existed when they were written.
                if tier_name == "LONG" and "consumed" not in payload:
                    tier_name = "MEDIUM"
                tier = CrystalTier(tier_name)
                crystal = MemoryCrystal(
                    campaign_id=campaign_id,
                    tier=tier,
                    content=payload.get("summary", ""),
                    ai_content=payload.get("ai_content", ""),
                    event_count=payload.get("event_count", 0),
                    consumed=False,
                    source_start_created_at=payload.get("source_start_created_at"),
                    # Real raw-event boundary; legacy crystals fall back to
                    # the time they were persisted.
                    source_end_created_at=payload.get("source_end_created_at") or event.created_at,
                    witnessed_by=list(payload.get("witnessed_by") or []),
                    memory_id=payload.get("memory_id", ""),
                    source=payload.get("source", ""),
                    observer=payload.get("observer", "player"),
                    confidence=float(payload.get("confidence") or 0.0),
                    importance=float(payload.get("importance") or 0.0),
                    visibility=payload.get("visibility", "player"),
                    related_entities=list(payload.get("related_entities") or []),
                    status=payload.get("status", "committed"),
                    theme_key=payload.get("theme_key", "") or "",
                    theme_keywords=list(payload.get("theme_keywords") or []),
                    source_memory_ids=list(payload.get("source_memory_ids") or []),
                )
            except (ValueError, TypeError, KeyError):
                continue
            if not crystal.memory_id:
                crystal.memory_id = derive_memory_id(
                    campaign_id, crystal.tier.value,
                    crystal.source_start_created_at, crystal.source_end_created_at,
                )
            if not crystal.confidence:
                crystal.confidence = TIER_CONFIDENCE.get(crystal.tier.value, 1.0)
            crystals.append(crystal)

        # A merge record says exactly which crystals went in; the positional
        # rule is only a guess for saves that predate those records.
        merged_ids = {
            doc_id for crystal in crystals
            for doc_id in (crystal.source_memory_ids or [])
            if doc_id
        }
        for crystal in crystals:
            if crystal.memory_id and crystal.memory_id in merged_ids:
                crystal.consumed = True
        for current_tier in (CrystalTier.SHORT, CrystalTier.MEDIUM, CrystalTier.LONG):
            if current_tier.next_tier is None:
                continue
            in_tier = [c for c in crystals if c.tier == current_tier]
            if merged_ids and any(c.memory_id in merged_ids for c in in_tier):
                continue
            next_count = sum(1 for c in crystals if c.tier == current_tier.next_tier)
            untracked = [c for c in in_tier if c.memory_id not in merged_ids]
            for crystal in untracked[: next_count * self.CONSOLIDATION_COUNT]:
                crystal.consumed = True

        self._crystals[campaign_id] = crystals
        short = [c for c in crystals if c.tier == CrystalTier.SHORT]
        if short:
            self._last_crystal_cursor[campaign_id] = short[-1].source_end_created_at
        else:
            self._last_crystal_cursor.pop(campaign_id, None)
        return crystals


    def render_permanent_context(self, campaign_id: str) -> str:
        """Render only the MEMORY-tier crystals (permanent canon) as a cacheable block.

        Used by the FASE 2 zone split: this immutable, append-only canon lives in the
        cached zone, separate from the volatile recent-tier / DELTA context.
        """
        memory_crystals = [
            c for c in self._crystals.get(campaign_id, [])
            if c.tier == CrystalTier.MEMORY
        ]
        if not memory_crystals:
            return ""
        parts = ["=== PRMNT_MEM ==="]
        for c in memory_crystals:
            parts.append(self._with_provenance(c))
        return "\n".join(parts)


    @staticmethod
    def _with_provenance(crystal: MemoryCrystal) -> str:
        """Prefix crystal text with one line of provenance.

        Provenance travels with the text so the narrator can distinguish a
        verbatim record from a twice-consolidated paraphrase. Crystals written
        before provenance existed render exactly as before.
        """
        label = crystal.provenance_label()
        return f"{label}\n{crystal.ai_content}" if label else crystal.ai_content


    def _unconsumed_crystals(self, campaign_id: str, tier: CrystalTier) -> list[MemoryCrystal]:
        """Return crystals of a given tier that haven't been consolidated yet."""
        return [
            c for c in self._crystals.get(campaign_id, [])
            if c.tier == tier and not c.consumed
        ]


    def _latest_crystal(self, campaign_id: str, tier: CrystalTier) -> MemoryCrystal | None:
        for crystal in reversed(self._crystals.get(campaign_id, [])):
            if crystal.tier == tier:
                return crystal
        return None


    # ── Persistence ─────────────────────────────────────────────────

    def _persist_crystal(self, campaign_id: str, crystal: MemoryCrystal) -> None:
        try:
            self._store.append(
                campaign_id=campaign_id,
                event_type=EventType.MEMORY_CRYSTAL,
                payload={
                    "tier": crystal.tier.value,
                    "summary": crystal.content,
                    "ai_content": crystal.ai_content,
                    "event_count": crystal.event_count,
                    "consumed": crystal.consumed,
                    "witnessed_by": list(crystal.witnessed_by or []),
                    "audience_policy": self.AUDIENCE_POLICY if crystal.audience_resolved else None,
                    # Real raw-event span, so rebuild restores the true crystal
                    # cursor instead of jumping to this event's persist time.
                    "source_start_created_at": crystal.source_start_created_at,
                    "source_end_created_at": crystal.source_end_created_at,
                    # Provenance: why this memory exists, who it belongs to and
                    # how far to trust the wording.
                    "memory_id": crystal.memory_id,
                    "source": crystal.source,
                    "observer": crystal.observer,
                    "confidence": crystal.confidence,
                    "importance": crystal.importance,
                    "visibility": crystal.visibility,
                    "related_entities": list(crystal.related_entities or []),
                    "status": crystal.status,
                    # Theme-driven consolidation: which thread this crystal
                    # belongs to and which summaries it replaced, so a merged
                    # paraphrase stays traceable to its sources.
                    "theme_key": crystal.theme_key,
                    "theme_keywords": list(crystal.theme_keywords or []),
                    "source_memory_ids": list(crystal.source_memory_ids or []),
                },
                narrative_time_delta=0,
                location="memory",
                entities=[],
            )
        except Exception:
            logger.warning(
                "Failed to persist %s crystal for campaign %s",
                crystal.tier.value, campaign_id, exc_info=True,
            )


    # ── Event helpers ───────────────────────────────────────────────

    def _get_uncrystallized_events(self, campaign_id: str, limit: int) -> list[Event]:
        cursor = self._last_crystal_cursor.get(campaign_id)
        return self._store.get_after(
            campaign_id=campaign_id,
            after_created_at=cursor,
            limit=limit,
            event_types=list(self.CRYSTALLIZE_EVENT_TYPES),
        )


    def _event_to_compact_line(self, event: Event) -> str:
        type_code = {
            EventType.PLAYER_ACTION: "PA",
            EventType.NARRATOR_RESPONSE: "NR",
            EventType.WORLD_TICK: "WT",
            EventType.COMBAT_RESULT: "CR",
            EventType.TIMESKIP: "TS",
        }.get(event.event_type, event.event_type.value[:2])

        if event.event_type == EventType.TIMESKIP:
            seconds = int(event.payload.get("seconds", 0) or 0)
            return f"{type_code}:{seconds}s"

        text = str(event.payload.get("text", "")).replace("\n", " ").strip()
        if not text and event.event_type == EventType.COMBAT_RESULT:
            outcome = str(event.payload.get("outcome", "")).strip()
            quality = event.payload.get("quality", "")
            text = f"{outcome}/{quality}"

        if not text:
            return ""

        if len(text) > 160:
            text = text[:157] + "..."
        return f"{type_code}:{text}"


    def _format_event_batch(self, events: list[Event]) -> str:
        lines: list[str] = []
        for event in events:
            compact = self._event_to_compact_line(event)
            if compact:
                lines.append(compact)
        return "\n".join(lines) if lines else "(no relevant events)"


    # ── Fallbacks ───────────────────────────────────────────────────

    def _fallback_short(self, events: list[Event]) -> str:
        """Fallback SHORT crystal when LLM compression fails.

        Produces a minimal structured-JSON entry that matches the crystal
        schema so downstream consumers parse it the same way as a normal
        LLM-generated crystal. No lossy truncation — every unique event
        line survives.
        """
        fallback_events: list[dict] = []
        seen: set[str] = set()
        for event in events:
            line = self._event_to_compact_line(event)
            if not line:
                continue
            key = line.lower()
            if key in seen:
                continue
            seen.add(key)
            fallback_events.append({
                "who": "",
                "action": line,
                "where": getattr(event, "location", "") or "",
                "result": "",
            })
        payload = {
            "events": fallback_events,
            "characters": {},
            "items": [],
            "promises_or_missions": [],
            "world_facts": [],
        }
        return json.dumps(payload, ensure_ascii=False)


    @staticmethod
    def _fallback_player_summary(events: list[Event]) -> str:
        snippets: list[str] = []
        seen: set[str] = set()
        for event in events[-8:]:
            text = str(event.payload.get("text", "")).strip()
            if text:
                normalized = text.replace("\n", " ")
                key = normalized.lower()
                if key in seen:
                    continue
                seen.add(key)
                snippets.append(normalized)
        if not snippets:
            return "No significant events were recorded recently."
        joined = " ".join(snippets)
        if len(joined) > 480:
            joined = joined[:477] + "..."
        return joined
