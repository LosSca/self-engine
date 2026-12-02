from __future__ import annotations
from dataclasses import dataclass, field
from app.services.retrieval.query_builder import build_graph_query, build_memory_query
import logging
from app.engines.memory_crystals import (
    CrystalTier,
    MemoryCrystal,
)
from app.engines.memory_engine_support import _extract_keywords, _rag_crystals_enabled, estimate_tokens_for_crystal


logger = logging.getLogger(__name__)


class MemoryEngineContextMixin:
    def _compute_crystals_budget(self, context_window: int) -> int:
        if context_window <= 0:
            return self._CRYSTALS_MIN_BUDGET_TOKENS
        budget = int(context_window * self._CRYSTALS_CONTEXT_FRACTION)
        return max(
            self._CRYSTALS_MIN_BUDGET_TOKENS,
            min(self._CRYSTALS_MAX_BUDGET_TOKENS, budget),
        )


    def _select_ranked_crystals(
        self,
        campaign_id: str,
        tier: CrystalTier,
        query_text: str = "",
        *,
        query_keywords: set[str],
        active_npc_names: set[str],
        location_keywords: set[str],
        token_budget: int,
        scene_entities: set[str] | None = None,
        task_keywords: set[str] | None = None,
    ) -> list[MemoryCrystal]:
        """Score unconsumed crystals of `tier` and return top-N within budget.

        Crystals are ranked by `_score_crystal` - or, with MEMORY_RETRIEVAL=
        hybrid, by the fused retrieval channels - then included greedily until
        the per-tier token budget runs out. Ordering of the returned list is
        chronological (oldest -> newest) so the narrator sees the natural arc.
        """
        unconsumed = self._unconsumed_crystals(campaign_id, tier)
        if not unconsumed:
            return []

        entities = scene_entities or set()
        tasks = task_keywords or set()
        tier_size = len(unconsumed)
        ranked = self._hybrid_recall(
            campaign_id,
            unconsumed,
            query_text=query_text,
            active_npc_names=active_npc_names,
            location_keywords=location_keywords,
            scene_entities=entities,
            task_keywords=tasks,
        )
        if ranked is None:
            scored: list[tuple[float, int, MemoryCrystal]] = []
            for rank, crystal in enumerate(unconsumed):
                score = self._score_crystal(
                    crystal=crystal,
                    rank_within_tier=rank,
                    tier_size=tier_size,
                    query_keywords=query_keywords,
                    active_npc_names=active_npc_names,
                    location_keywords=location_keywords,
                    scene_entities=entities,
                    task_keywords=tasks,
                )
                scored.append((score, rank, crystal))

            # Highest score first; ties broken by recency (higher rank = newer).
            scored.sort(key=lambda x: (-x[0], -x[1]))
            ordered = [crystal for _, _, crystal in scored]
        else:
            ordered = ranked

        selected: list[MemoryCrystal] = []
        used_tokens = 0
        for crystal in ordered:
            cost = estimate_tokens_for_crystal(crystal)
            if used_tokens + cost > token_budget and selected:
                break
            selected.append(crystal)
            used_tokens += cost

        # Restore chronological order for narrator readability. The hybrid
        # path already returns chronological order; sorting again is harmless
        # and leaves the legacy path's behaviour unchanged.
        selected.sort(
            key=lambda c: (c.source_start_created_at or "", c.memory_id)
        )
        return selected


    def _select_permanent_crystals(
        self,
        campaign_id: str,
        *,
        query_text: str = "",
        query_keywords: set[str],
        active_npc_names: set[str],
        location_keywords: set[str],
        scene_entities: set[str],
        task_keywords: set[str],
        token_budget: int,
        rag_on: bool,
    ) -> list[MemoryCrystal]:
        """Pick the MEMORY-tier crystals this turn actually needs.

        The old behavior injected every permanent crystal into every prompt.
        That is what made a long campaign's system prompt grow without bound
        and buried the two lines relevant to the current scene under a hundred
        lines about places the player left forty turns ago.

        Two things are never dropped: a crystal marked `always_include` (the
        caller decided it is canonical) and anything the scene names. The rest
        compete on score inside the same token budget the other tiers use, and
        the result keeps chronological order so the narrator still reads a
        story rather than a search result.

        With no query at all (rag_on False) the historical "include the whole
        tier" behavior is kept: there is nothing to rank against, and the
        generation endpoints rely on the full recap.

        With MEMORY_RETRIEVAL=hybrid the optional crystals are ordered by the
        fused retrieval channels instead of by _score_crystal alone; the
        legacy ordering stays one of those channels, so this widens recall
        rather than replacing it.
        """
        permanent = [
            c for c in self._crystals.get(campaign_id, [])
            if c.tier == CrystalTier.MEMORY
        ]
        if not permanent:
            return []
        if not rag_on:
            return permanent

        pinned = [c for c in permanent if c.always_include]
        optional = [c for c in permanent if not c.always_include]

        # Position map rather than permanent.index(crystal): equality on a
        # dataclass is a 25-field comparison, which turned this loop quadratic
        # on campaigns with many permanent crystals.
        positions = {id(crystal): rank for rank, crystal in enumerate(permanent)}
        used_tokens = 0
        chosen: list[tuple[int, MemoryCrystal]] = []
        for crystal in pinned:
            cost = estimate_tokens_for_crystal(crystal)
            # A pinned memory is kept even when it overflows: dropping canon
            # silently is the one failure this method must not have.
            chosen.append((positions[id(crystal)], crystal))
            used_tokens += cost

        tier_size = len(optional)
        ranked = self._hybrid_recall(
            campaign_id,
            optional,
            query_text=query_text,
            active_npc_names=active_npc_names,
            location_keywords=location_keywords,
            scene_entities=scene_entities,
            task_keywords=task_keywords,
        )
        if ranked is None:
            # MEMORY_RETRIEVAL=score: exactly the pre-P2 ordering.
            scored: list[tuple[float, int, MemoryCrystal]] = []
            for rank, crystal in enumerate(optional):
                score = self._score_crystal(
                    crystal=crystal,
                    rank_within_tier=rank,
                    tier_size=tier_size,
                    query_keywords=query_keywords,
                    active_npc_names=active_npc_names,
                    location_keywords=location_keywords,
                    scene_entities=scene_entities,
                    task_keywords=task_keywords,
                )
                scored.append((score, rank, crystal))
            scored.sort(key=lambda item: (-item[0], -item[1]))
            ordered = [crystal for _, _, crystal in scored]
        else:
            ordered = ranked
        for crystal in ordered:
            cost = estimate_tokens_for_crystal(crystal)
            if used_tokens + cost > token_budget and chosen:
                continue
            chosen.append((positions[id(crystal)], crystal))
            used_tokens += cost

        chosen.sort(key=lambda item: item[0])
        return [crystal for _, crystal in chosen]


    # ── Context window builder ──────────────────────────────────────

    def _render_memory_tiers(
        self,
        campaign_id: str,
        *,
        query_text: str,
        active_npc_names: set[str] | None,
        location: str,
        context_window: int,
        include_permanent: bool,
        task_focus: str,
    ) -> list[str]:
        """The PRMNT/ARC/MID/RCNT blocks, computed once for both builders.

        The two builders used to carry identical copies of this ~60 lines,
        which is how the async path quietly drifted out of step with the sync
        one. Everything that decides *which* crystals are recalled lives here,
        so a change cannot land in only one of them.
        """
        parts: list[str] = []
        rag_on = _rag_crystals_enabled() and bool(
            query_text or active_npc_names or location
        )
        npc_names = {n.lower() for n in (active_npc_names or set()) if n}
        query_keywords = _extract_keywords(query_text)
        location_keywords = _extract_keywords(location)
        # Everything the scene names, for the provenance-aware entity term.
        scene_entities = set(npc_names) | set(location_keywords)
        # Only the context-pack caller knows the open task; without it the
        # task term contributes nothing and ranking is unchanged.
        task_keywords = _extract_keywords(task_focus or "")
        budget = self._compute_crystals_budget(context_window)

        # MEMORY tier. When include_permanent is False the caller renders this
        # tier separately (FASE 2 cached zone).
        if include_permanent:
            permanent = self._select_permanent_crystals(
                campaign_id,
                query_text=query_text,
                query_keywords=query_keywords,
                active_npc_names=npc_names,
                location_keywords=location_keywords,
                scene_entities=scene_entities,
                task_keywords=task_keywords,
                token_budget=budget,
                rag_on=rag_on,
            )
            if permanent:
                parts.append("=== PRMNT_MEM ===")
                for c in permanent:
                    parts.append(c.ai_content)

        tiers = (
            (CrystalTier.LONG, "=== ARC_MEM ==="),
            (CrystalTier.MEDIUM, "=== MID_MEM ==="),
            (CrystalTier.SHORT, "=== RCNT_MEM ==="),
        )
        if rag_on:
            tier_budget = budget // 3
            for tier, header in tiers:
                ranked = self._select_ranked_crystals(
                    campaign_id, tier,
                    query_text=query_text,
                    query_keywords=query_keywords,
                    active_npc_names=npc_names,
                    location_keywords=location_keywords,
                    token_budget=tier_budget,
                    scene_entities=scene_entities,
                    task_keywords=task_keywords,
                )
                if ranked:
                    parts.append(header)
                    for c in ranked:
                        parts.append(c.ai_content)
        else:
            for tier, header in tiers:
                tier_crystals = self._unconsumed_crystals(campaign_id, tier)
                if tier_crystals:
                    parts.append(header)
                    for c in tier_crystals[-3:]:
                        parts.append(c.ai_content)
        return parts

    def build_context_window(
        self,
        campaign_id: str,
        query_text: str = "",
        active_npc_names: set[str] | None = None,
        location: str = "",
        context_window: int = 0,
        include_permanent: bool = True,
        task_focus: str = "",
    ) -> str:
        """Build the WORLD MEMORY section for the narrator's system prompt.

        Pyramid structure — each tier provides progressively broader context:
        - MEMORY: permanent world facts, ranked by relevance to the scene when
          a query exists (pinned crystals are always kept); the whole tier
          only when there is nothing to rank against.
        - LONG / MEDIUM / SHORT: ranked by relevance to (query, NPCs, location)
          when those are provided AND the RAG flag is on. Otherwise falls back
          to the legacy "last 3 unconsumed" behavior (preserves old tests and
          callers that don't have query context, e.g. routes_game generation).
        - DELTA: raw uncrystallized events (last few).
        """
        parts: list[str] = self._render_memory_tiers(
            campaign_id,
            query_text=query_text,
            active_npc_names=active_npc_names,
            location=location,
            context_window=context_window,
            include_permanent=include_permanent,
            task_focus=task_focus,
        )

        # Raw uncrystallized events (the freshest context)
        raw_tail = self._get_uncrystallized_events(campaign_id, limit=10)
        if raw_tail:
            parts.append("=== DELTA ===")
            for event in raw_tail:
                compact = self._event_to_compact_line(event)
                if compact:
                    parts.append(compact)

        return "\n".join(parts)


    async def build_context_window_async(
        self,
        campaign_id: str,
        query_text: str = "",
        active_npc_names: set[str] | None = None,
        location: str = "",
        context_window: int = 0,
        include_permanent: bool = True,
        task_focus: str = "",
    ) -> str:
        """Async version with optional Graphiti fact retrieval. Same RAG semantics."""
        parts: list[str] = self._render_memory_tiers(
            campaign_id,
            query_text=query_text,
            active_npc_names=active_npc_names,
            location=location,
            context_window=context_window,
            include_permanent=include_permanent,
            task_focus=task_focus,
        )
        # The entity query below runs against resolved names; normalise them
        # the same way the tier renderer does instead of leaving None behind.
        active_npc_names = {n.lower() for n in (active_npc_names or set()) if n}

        # Graphiti world facts (if available)
        if self._graphiti:
            raw_tail = self._get_uncrystallized_events(campaign_id, limit=5)
            compact_recent = [self._event_to_compact_line(event) for event in raw_tail]
            recent_text = " ".join(line for line in compact_recent if line)
            # The graph indexes entities, not paragraphs. Searching with the
            # whole event tail (the previous behaviour) matched almost nothing,
            # because Graphiti compares the query against indexed node names;
            # so the query names the active NPCs and the current location, and
            # only falls back to the tail when no entity is known.
            graph_query_text = build_graph_query(
                location=location,
                active_npcs=active_npc_names,
                player_input=query_text,
            ).text()
            if not graph_query_text:
                graph_query_text = build_memory_query(
                    query_text=query_text,
                    location=location,
                    active_npcs=active_npc_names,
                    recent_events=recent_text,
                ).text()
            if graph_query_text:
                try:
                    facts = await self._graphiti.search(campaign_id, graph_query_text, limit=8)
                    if facts:
                        parts.append("=== WORLD FACTS ===")
                        for f in facts:
                            parts.append(f"- {f['fact']}")
                except (RuntimeError, OSError, ValueError, TypeError, KeyError, LookupError) as exc:
                    # The graph is an optional channel: a dead Neo4j must not
                    # take the memory window with it, but it must be visible.
                    logger.warning(
                        "Graphiti fact recall failed for campaign %s: %s", campaign_id, exc
                    )

        raw_tail = self._get_uncrystallized_events(campaign_id, limit=10)
        if raw_tail:
            parts.append("=== DELTA ===")
            for event in raw_tail:
                compact = self._event_to_compact_line(event)
                if compact:
                    parts.append(compact)

        return "\n".join(parts)
