from __future__ import annotations
from app.services.memory_perspective import BELIEVES, Claim, NpcPerspective, build_perspective, facts_for_prompt, filter_facts_for_observer
import logging
from app.engines.memory_crystals import (
    CrystalTier,
    _normalized_witnesses,
)


logger = logging.getLogger(__name__)


class MemoryEnginePerspectiveMixin:
    def build_npc_knowledge_window(
        self,
        campaign_id: str,
        npc_name: str,
        perspective: "NpcPerspective | None" = None,
    ) -> str:
        """Return only verified witnessed summaries and a bounded, witnessed recent raw tail.

        When a perspective is supplied, the fact block is added *after* the
        witness filter and *from* that perspective only, so this character sees
        its own claims - including ones the world contradicts - and nothing
        else. Building the facts here rather than in a prompt template is the
        P3 rule: permission filtering must happen before the context exists.
        """
        name_key = npc_name.strip().casefold() if npc_name else ""
        if not name_key:
            return ""
        self._resolve_crystal_audiences(campaign_id)
        crystals = self._crystals.get(campaign_id, [])
        parts: list[str] = []

        for tier, header in (
            (CrystalTier.MEMORY, "=== PRMNT_MEM (witnessed) ==="),
            (CrystalTier.LONG, "=== ARC_MEM (witnessed) ==="),
            (CrystalTier.MEDIUM, "=== MID_MEM (witnessed) ==="),
            (CrystalTier.SHORT, "=== RCNT_MEM (witnessed) ==="),
        ):
            tier_crystals = [
                c for c in crystals
                if c.tier == tier
                and (tier == CrystalTier.MEMORY or not c.consumed)
                and name_key in _normalized_witnesses(c.witnessed_by)
            ]
            if tier_crystals:
                parts.append(header)
                for c in tier_crystals:
                    parts.append(c.ai_content)

        # Keep witnessed raw recall even when a mixed-audience summary cannot be shared.
        raw_tail = [
            event for event in self._store.get_recent(campaign_id, limit=self.MAX_CRYSTALLIZE_EVENTS)
            if event.event_type in self.CRYSTALLIZE_EVENT_TYPES
        ][-self.NPC_RAW_EVENT_LIMIT:]
        witnessed_raw = [ev for ev in raw_tail if name_key in _normalized_witnesses(ev.witnessed_by)]
        if witnessed_raw:
            parts.append("=== DELTA (witnessed) ===")
            for event in witnessed_raw:
                compact = self._event_to_compact_line(event)
                if compact:
                    parts.append(compact)

        # Facts last: they are conclusions drawn from everything above, and the
        # prompt reads top-down. A perspective already carries the permission
        # decision, so the only work left here is rendering.
        if perspective is not None:
            my_facts = self._npc_facts(campaign_id, npc_name)
            lines = facts_for_prompt(my_facts, observer=npc_name, perspective=perspective)
            if lines:
                parts.append("=== FACTS (yours to know) ===")
                parts.extend(lines)

        return "\n".join(parts)


    def _npc_facts(self, campaign_id: str, npc_name: str) -> list:
        """Live facts this campaign has, before any per-NPC filtering."""
        if self._facts is None:
            return []
        try:
            return self._facts.find_facts(campaign_id) or []
        except (RuntimeError, OSError, ValueError, TypeError, KeyError, LookupError) as exc:
            # Fact storage is optional: a broken memory.db must not cost the NPC
            # the witnessed summaries it can still legitimately see.
            logger.warning("Fact recall failed for campaign %s: %s", campaign_id, exc)
            return []


    def build_npc_perspective(
        self,
        campaign_id: str,
        npc_name: str,
        beliefs: "list | None" = None,
    ) -> "NpcPerspective | None":
        """Assemble one character's perspective from facts, not from prose.

        The world facts are filtered to what this NPC may observe *here*, so a
        caller cannot pass an unfiltered list and expect the prompt layer to
        catch it later.
        """
        name_key = (npc_name or "").strip()
        if not name_key:
            return None
        decided = filter_facts_for_observer(self._npc_facts(campaign_id, name_key), name_key)
        return build_perspective(
            name_key,
            facts=decided,
            observations=self._witnessed_event_ids(campaign_id, name_key),
            beliefs=list(beliefs or ()) + self.stored_beliefs(campaign_id, name_key),
        )


    def stored_beliefs(self, campaign_id: str, npc_name: str) -> list:
        """Claims this character has been told, read back from its own mind.

        The NPC mind already stores per-character thoughts as key/value pairs;
        a thought key of the form "belief:<predicate>:<subject>" is a claim the
        character holds and is the one write path this layer needs, because the
        dialogue and rumour code can record "the duke was told Eileen is dead"
        without a second database. Unreadable thoughts degrade to no claims: a
        character with no beliefs is the normal case, not an error.
        """
        if self._minds is None:
            return []
        try:
            mind = self._minds.get_mind(campaign_id, npc_name)
        except (RuntimeError, ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
            logger.debug("no stored beliefs for %s: %s", npc_name, exc)
            return []
        thoughts = getattr(mind, "thoughts", None) or {}
        claims: list = []
        for key, thought in thoughts.items():
            text_key = str(key or "")
            if not text_key.lower().startswith("belief:"):
                continue
            # "belief:<predicate>:<subject>[:<optional note>]" - the subject
            # and predicate are both free text, so only the first three fields
            # are structural; a label after them is ignored rather than parsed.
            parts = text_key.split(":")
            if len(parts) < 3:
                continue
            _, predicate, subject = parts[0], parts[1], parts[2]
            value = str(getattr(thought, "value", thought) or "").strip()
            if not (subject.strip() and predicate.strip() and value):
                continue
            claims.append(
                Claim(
                    subject_id=subject.strip(),
                    predicate=predicate.strip(),
                    object_value=value,
                    stance=BELIEVES,
                    confidence=0.5,
                    note="told to them",
                )
            )
        return claims


    def _witnessed_event_ids(self, campaign_id: str, npc_name: str, limit: int = 40) -> list:
        name_key = npc_name.strip().casefold() if npc_name else ""
        if not name_key or self._store is None:
            return []
        try:
            recent = self._store.get_recent(campaign_id, limit=self.MAX_CRYSTALLIZE_EVENTS)
        except (RuntimeError, OSError, ValueError, TypeError, KeyError, LookupError):
            return []
        out = []
        for event in recent:
            if event.event_type in self.CRYSTALLIZE_EVENT_TYPES and name_key in _normalized_witnesses(event.witnessed_by):
                out.append(event.id)
        return out[-limit:]
