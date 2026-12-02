from __future__ import annotations
import json
import re
from types import SimpleNamespace
from app.engines.memory_consolidation import consolidation_mode, select_merge_batch, theme_keywords
from app.utils.json_parsing import parse_json_dict
import logging
from app.engines.memory_crystals import (
    TIER_CONFIDENCE,
    _CRYSTAL_PROMPTS,
    CrystalTier,
    MemoryCrystal,
    _common_witnesses,
    _display_witnesses,
    stamp_provenance,
)


logger = logging.getLogger(__name__)


class MemoryEngineCrystallizeMixin:
    # ── SHORT crystal creation (from raw events) ────────────────────

    async def crystallize_short(self, campaign_id: str, language: str = "en") -> MemoryCrystal | None:
        """Create a SHORT crystal from recent uncrystallized events."""
        events = self._get_uncrystallized_events(
            campaign_id, limit=self.MAX_CRYSTALLIZE_EVENTS,
        )
        if not events:
            return None

        events_text = self._format_event_batch(events)
        ai_content, player_summary = await self._compress_with_llm(
            tier=CrystalTier.SHORT,
            source_text=events_text,
            max_tokens=2048,
            language=language,
        )
        if not ai_content:
            ai_content = self._fallback_short(events)
        if not player_summary:
            player_summary = self._fallback_player_summary(events)

        witnessed_by = _common_witnesses(events)
        crystal = MemoryCrystal(
            campaign_id=campaign_id,
            tier=CrystalTier.SHORT,
            content=player_summary,
            ai_content=ai_content,
            event_count=len(events),
            source_start_created_at=events[0].created_at,
            source_end_created_at=events[-1].created_at,
            witnessed_by=witnessed_by,
            audience_resolved=True,
        )
        stamp_provenance(crystal, sources=events, source="events")
        self._crystals.setdefault(campaign_id, []).append(crystal)
        self._persist_crystal(campaign_id, crystal)
        self._last_crystal_cursor[campaign_id] = events[-1].created_at
        logger.info(
            "SHORT crystal created: %d events → %d chars ai_content "
            "(campaign %s, witnesses=%s)",
            len(events), len(ai_content), campaign_id, witnessed_by,
        )
        return crystal


    # ── Tier consolidation (SHORT→MEDIUM→LONG→MEMORY) ──────────────

    async def _consolidate_tier(
        self, campaign_id: str, target_tier: CrystalTier, language: str = "en",
    ) -> MemoryCrystal | None:
        """Consolidate N crystals of the previous tier into 1 of target_tier."""
        prev_tier = target_tier.previous_tier
        if prev_tier is None:
            return None

        unconsumed = self._unconsumed_crystals(campaign_id, prev_tier)
        if len(unconsumed) < self.CONSOLIDATION_COUNT:
            return None

        # What belongs together is decided by thread, not by age: crystals that
        # share an entity (one plot line) merge with each other, and a crystal
        # the engine pinned as pivotal is never merged at all. In time mode
        # (MEMORY_CONSOLIDATION=time) this returns the historical oldest-N batch.
        to_merge = select_merge_batch(
            unconsumed, count=self.CONSOLIDATION_COUNT, mode=consolidation_mode(),
        )
        if len(to_merge) < 2:
            return None
        source_text = "\n---\n".join(c.ai_content for c in to_merge)
        merged_keywords = theme_keywords(to_merge)

        max_tokens = {
            CrystalTier.MEDIUM: 4096,
            CrystalTier.LONG: 8192,
            CrystalTier.MEMORY: 12288,
        }.get(target_tier, 4096)

        ai_content, player_summary = await self._compress_with_llm(
            tier=target_tier,
            source_text=source_text,
            max_tokens=max_tokens,
            language=language,
        )
        if not ai_content:
            # Fallback when LLM consolidation fails: keep all source ai_content
            # blobs verbatim as a JSON array so downstream consumers can still
            # parse / read each one. Lossless beats lossy here.
            ai_content = json.dumps(
                [c.ai_content for c in to_merge], ensure_ascii=False,
            )
        if not player_summary:
            player_summary = " ".join(c.content for c in to_merge)

        total_events = sum(c.event_count for c in to_merge)
        self._resolve_crystal_audiences(campaign_id)

        crystal = MemoryCrystal(
            campaign_id=campaign_id,
            tier=target_tier,
            content=player_summary,
            ai_content=ai_content,
            event_count=total_events,
            source_start_created_at=to_merge[0].source_start_created_at,
            source_end_created_at=to_merge[-1].source_end_created_at,
            witnessed_by=_common_witnesses(to_merge),
            audience_resolved=True,
        )
        stamp_provenance(
            crystal,
            sources=to_merge,
            source="consolidation",
            importance=max((c.importance for c in to_merge), default=0.0),
        )
        # A merge inherits its sources' provenance: the same observers, the
        # lowest confidence among them, and the union of mentioned names.
        crystal.witnessed_names = _display_witnesses(
            [SimpleNamespace(witnessed_by=c.witnessed_names or c.witnessed_by) for c in to_merge],
            crystal.witnessed_by or [],
        )
        crystal.observer = to_merge[0].observer or "player"
        # A merge is never as trustworthy as its own tier default: it is a
        # paraphrase of paraphrases, so step down one notch as well.
        inherited_confidence = min(
            [TIER_CONFIDENCE.get(crystal.tier.value, 1.0)] + [c.confidence for c in to_merge if c.confidence]
        )
        crystal.confidence = round(max(0.0, inherited_confidence - 0.02), 4)
        inherited = []
        for source_crystal in to_merge:
            for name in source_crystal.related_entities:
                if name not in inherited:
                    inherited.append(name)
        crystal.related_entities = inherited[:12]
        # The thread a merge came from, so a later retrieval can tell "this is
        # the Eileen arc" from "these four unrelated scenes". Keywords are
        # recorded alongside because the merged prose is what gets retrieved,
        # and a short tag list survives even when the model's paraphrase drops
        # a name.
        crystal.theme_key = (
            to_merge[0].related_entities[0] if to_merge and to_merge[0].related_entities else ""
        )
        crystal.theme_keywords = merged_keywords[:12]
        crystal.source_memory_ids = [
            (c.memory_id or "") for c in to_merge if getattr(c, "memory_id", "")
        ]
        self._crystals.setdefault(campaign_id, []).append(crystal)
        self._persist_crystal(campaign_id, crystal)

        # Mark source crystals as consumed
        for c in to_merge:
            c.consumed = True

        logger.info(
            "%s crystal created: %d %s crystals → %d chars ai_content (%d total events, campaign %s)",
            target_tier.value, len(to_merge), prev_tier.value,
            len(ai_content), total_events, campaign_id,
        )
        return crystal


    async def cascade_consolidation(self, campaign_id: str, language: str = "en") -> list[MemoryCrystal]:
        """Run the full consolidation cascade: SHORT→MEDIUM→LONG→MEMORY.

        After creating a SHORT crystal, checks if enough unconsumed crystals
        exist at each tier to trigger the next consolidation level.
        Returns all newly created crystals.
        """
        created: list[MemoryCrystal] = []
        for target_tier in (CrystalTier.MEDIUM, CrystalTier.LONG, CrystalTier.MEMORY):
            crystal = await self._consolidate_tier(campaign_id, target_tier, language=language)
            if crystal:
                created.append(crystal)
            else:
                break  # No point checking higher tiers if this one didn't trigger
        return created


    # ── Auto-crystallize (called from game_session) ─────────────────

    async def auto_crystallize_if_needed(self, campaign_id: str, language: str = "en") -> MemoryCrystal | None:
        """Auto-crystallize when raw events exceed threshold, then cascade."""
        if campaign_id in self._crystallizing:
            return None

        pending_events = self._get_uncrystallized_events(
            campaign_id, limit=self.AUTO_CRYSTALLIZE_THRESHOLD + 1,
        )
        if len(pending_events) < self.AUTO_CRYSTALLIZE_THRESHOLD:
            return None

        self._crystallizing.add(campaign_id)
        try:
            logger.info(
                "Auto-crystallizing %d events for campaign %s",
                len(pending_events), campaign_id,
            )
            short_crystal = await self.crystallize_short(campaign_id, language=language)
            if short_crystal:
                # Cascade: check if we can consolidate higher tiers
                cascaded = await self.cascade_consolidation(campaign_id, language=language)
                if cascaded:
                    logger.info(
                        "Cascade created %d higher-tier crystals: %s",
                        len(cascaded),
                        [c.tier.value for c in cascaded],
                    )
            return short_crystal
        except Exception:
            logger.warning("Auto-crystallization failed for campaign %s", campaign_id, exc_info=True)
            return None
        finally:
            self._crystallizing.discard(campaign_id)


    # ── Backward compat: crystallize() delegates to crystallize_short ──

    async def crystallize(
        self,
        campaign_id: str,
        tier: CrystalTier = CrystalTier.SHORT,
        force: bool = False,
        language: str = "en",
    ) -> MemoryCrystal:
        """Backward-compatible crystallize. SHORT → crystallize_short, others → consolidate."""
        if tier == CrystalTier.SHORT:
            result = await self.crystallize_short(campaign_id, language=language)
            if result:
                return result
            # Return latest if nothing new
            latest = self._latest_crystal(campaign_id, CrystalTier.SHORT)
            if latest:
                return latest
            return MemoryCrystal(
                campaign_id=campaign_id, tier=tier,
                content="No events yet.", ai_content="MEM:EMPTY", event_count=0,
            )
        else:
            result = await self._consolidate_tier(campaign_id, tier)
            if result:
                return result
            latest = self._latest_crystal(campaign_id, tier)
            if latest:
                return latest
            return MemoryCrystal(
                campaign_id=campaign_id, tier=tier,
                content="No events yet.", ai_content="MEM:EMPTY", event_count=0,
            )


    async def _compress_with_llm(
        self, tier: CrystalTier, source_text: str, max_tokens: int = 1024,
        language: str = "en",
    ) -> tuple[str, str]:
        """Compress source text using the tier-specific prompt. Returns (ai_content, summary).

        ai_content is a JSON string (the serialized 'ai' object from the LLM response),
        kept verbatim so that downstream consumers (build_context_window, NPC mind,
        consolidation prompts) can re-parse the structured facts.
        """
        prompt_text = _CRYSTAL_PROMPTS.get(tier, _CRYSTAL_PROMPTS[CrystalTier.SHORT])
        if language and language != "en":
            prompt_text += (
                f"\n\nLANGUAGE: Write all string values (descriptions, states, summaries, "
                f"promises, world_facts, summary) in {language}. Proper names stay exactly "
                f"as in the source."
            )
        messages = [
            {"role": "system", "content": prompt_text},
            {"role": "user", "content": source_text},
        ]
        try:
            raw = await self._llm.complete(messages=messages, max_tokens=max_tokens, reasoning=False)
            parsed = parse_json_dict(raw)
            if parsed:
                ai_value = parsed.get("ai", parsed.get("ai_memory", ""))
                if isinstance(ai_value, (dict, list)):
                    ai = json.dumps(ai_value, ensure_ascii=False)
                else:
                    ai = str(ai_value).strip()
                summary = str(parsed.get("summary", parsed.get("player_summary", ""))).strip()
                char_limit = self._AI_CHAR_LIMITS.get(tier, 2_000)
                if len(ai) > char_limit:
                    logger.warning(
                        "Crystal %s ai_content exceeds soft limit (%d > %d) — keeping full content",
                        tier.value, len(ai), char_limit,
                    )
                return ai, summary
        except Exception:
            logger.warning("LLM crystal compression failed for tier %s", tier.value, exc_info=True)
        return "", ""
