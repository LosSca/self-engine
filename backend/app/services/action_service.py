"""Unified action pipeline: the one entry point that changes game state.

Order of operations for one request:
  1. validate the request payload (Pydantic, at the API boundary)
  2. idempotency: a known request_id is replayed, never re-applied
  3. load the authoritative state and its world
  4. rules decide the outcome (deterministic, no LLM, no mutation)
  5. rejected -> explain the refusal, persist the request row, state untouched
  6. accepted -> apply effects, fire events, advance quests on a copy
  7. commit state + request row + domain events in ONE transaction, guarded by
     a compare-and-set on the version the turn was decided from
  8. narrate the turn that is now durable (prose only; cannot change state)

Narration deliberately runs after the commit. It is the expensive part of a turn,
and a turn that loses the compare-and-set race is decided again before any prose
exists, so a lost race costs no model call and no prose describing a version the
database rejected. The narrator receives the committed state and has no write
access. If it raises, times out, or invents a reward the rules did not award, the
prose is replaced by a deterministic description of what actually happened
(NarrativeResult.model == "fallback") and the reason is kept in .error. The turn
stays committed either way, and the outcome - prose written, or prose failed - is
recorded as a narrator.response / narrative.failed domain event next to the change
it describes.
"""
from __future__ import annotations

from app.services.action_service_support import (
    default_narrator_prompt,
    _prefs,
    narrator_style_notes,
    _now,
    logger,
    _ATTENDANCE,
    FACT_KINDS,
    _settled_event_rows,
)
from app.services.action_service_core import ActionServiceCoreMixin
from app.services.action_service_apply import ActionServiceApplyMixin
from app.services.action_service_effects import ActionServiceEffectsMixin
from app.services.action_service_narration import ActionServiceNarrationMixin
from app.services.action_service_world import ActionServiceWorldMixin
from app.services.action_service_knowledge import ActionServiceKnowledgeMixin


class ActionService(
    ActionServiceCoreMixin,
    ActionServiceApplyMixin,
    ActionServiceEffectsMixin,
    ActionServiceNarrationMixin,
    ActionServiceWorldMixin,
    ActionServiceKnowledgeMixin,
):
    """Deterministic, transactional action processing."""
