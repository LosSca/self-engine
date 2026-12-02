"""v1 narration post-processing: truncation continuation and the optional audit.

These cover the two capabilities the retired chat lane used to own: finishing a
token-limit cut and reviewing the finished prose before the player sees it.
"""
import asyncio

import pytest

from app.models.game import ActionRequest, RuleOutcome
from app.services.narrative_postprocess import (
    clean_truncated_response,
    fix_number_spacing,
    is_response_complete,
    join_continuation,
    render_recent_scene,
    render_world_context,
    splice_continuation,
)
from app.services.narrative_service import LLMNarrator
from app.services.world_service import build_initial_state
from tests.support import village_world


class ScriptedRouter:
    """Returns scripted replies in order; records every request it receives."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def complete(self, messages, **kwargs):
        self.calls.append({"messages": [dict(m) for m in messages], "kwargs": kwargs})
        if not self.replies:
            raise RuntimeError("no scripted reply left")
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class RecordingAuditor:
    """Stands in for AuditorEngine; records the prose and context it was given."""

    def __init__(self, result=None, error=None, delay=0.0):
        self.result = result
        self.error = error
        self.delay = delay
        self.calls = []

    async def audit(self, **kwargs):
        self.calls.append(kwargs)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        if self.result is not None:
            return self.result
        return kwargs["prose"], {"verdict": "clean", "prose_rewritten": False}


def _setup():
    world = village_world()
    state = build_initial_state(world, "camp-1")
    state.inventory = {"iron_key": 1}
    request = ActionRequest(
        campaign_id="camp-1",
        request_id="req-1",
        action="open",
        target_id="warehouse_door",
        params={"text": "I push the warehouse door open."},
    )
    outcome = RuleOutcome(ok=True, code="door_unlocked", message="You unlock the door.")
    knowledge = [
        {
            "id": "canon:gate",
            "kind": "canon",
            "layer": "world",
            "title": "The warehouse",
            "content": "The warehouse door is iron and opens inward.",
        },
        {
            "id": "history:1",
            "kind": "history",
            "layer": "history",
            "title": "Previous turn",
            "content": "You crossed the square and reached the warehouse.",
        },
    ]
    return world, state, request, outcome, knowledge


# ── truncation helpers ──────────────────────────────────────────────

def test_is_response_complete_reads_the_ending_not_the_length():
    assert is_response_complete("The door swings open.")
    assert is_response_complete("**Is anyone there?**")
    assert is_response_complete("")
    assert not is_response_complete("You step past the")
    assert not is_response_complete('She whispers, "Wait')


def test_join_continuation_restores_the_missing_space_only_when_needed():
    assert join_continuation("step past the", "threshold") == "step past the threshold"
    assert join_continuation("Wait", ", then.") == "Wait, then."
    assert join_continuation("done.", "Next") == "done. Next"


def test_splice_continuation_drops_a_repeated_scene_header():
    original = "Mars | Corridor\nThe lights fail."
    continuation = "Mars | Corridor\nYou keep walking."
    assert splice_continuation(original, continuation) == "Mars | Corridor\nThe lights fail. You keep walking."
    # A header with a different column count is real prose, not a repeat.
    other = "Engines | Hum"
    assert splice_continuation(original, other) == original + " Engines | Hum"


def test_clean_truncated_response_trims_only_when_most_text_is_complete():
    cut = "The corridor is long, quiet and utterly empty tonight. Then the lights flicker and the"
    assert clean_truncated_response(cut).endswith("tonight.")
    short_tail = "Cut. A very long unfinished second sentence that keeps going and going"
    assert clean_truncated_response(short_tail) == short_tail


def test_fix_number_spacing_separates_glued_numbers():
    assert fix_number_spacing("Grau3") == "Grau 3"
    assert fix_number_spacing("desde2005") == "desde 2005"


# ── continuation through the narrator ───────────────────────────────

async def test_truncated_narration_is_continued_and_spliced():
    world, state, request, outcome, _ = _setup()
    first = "The corridor stretches ahead, its lights flickering as you step past the"
    second = "threshold and into the cold."
    router = ScriptedRouter([first, second])

    result = await LLMNarrator(router).narrate(request, outcome, state, world)

    assert result.status == "ok", result.error
    assert result.text == first + " " + second
    assert len(router.calls) == 2
    followup = router.calls[1]["messages"]
    assert followup[-2] == {"role": "assistant", "content": first}
    assert "Continue the narrative EXACTLY where you stopped" in followup[-1]["content"]
    # The settled facts and system prompt are preserved across the repair pass.
    assert followup[0]["role"] == "system"
    assert "Settled game facts" in followup[1]["content"]


async def test_continuation_failure_keeps_the_turn_and_the_prose():
    world, state, request, outcome, _ = _setup()
    first = "The corridor stretches ahead, its lights flickering as you step past the"
    router = ScriptedRouter([first, RuntimeError("upstream 503")])

    result = await LLMNarrator(router).narrate(request, outcome, state, world)

    assert result.status == "ok", result.error
    assert result.text == first
    assert len(router.calls) == 2


async def test_short_incomplete_reply_is_completed_too():
    # Parity with the retired lane: any unfinished reply earns one repair pass,
    # not only long paragraphs. Short complete replies are covered above.
    world, state, request, outcome, _ = _setup()
    router = ScriptedRouter(["Right", "now."])

    result = await LLMNarrator(router).narrate(request, outcome, state, world)

    assert result.status == "ok", result.error
    assert result.text == "Right now."
    assert len(router.calls) == 2


# ── auditor ─────────────────────────────────────────────────────────

async def test_audit_corrects_prose_with_world_context_and_player_line():
    world, state, request, outcome, knowledge = _setup()
    fixed = "You lean into the iron and it gives way."
    auditor = RecordingAuditor(
        result=(
            fixed,
            {"verdict": "corrected", "prose_rewritten": True,
             "corrections": [{"rule_violated": "agency", "reasoning": "rendered input"}]},
        )
    )
    narrator = LLMNarrator(ScriptedRouter(["The door opens."]), auditor=auditor)

    result = await narrator.narrate(
        request, outcome, state, world, knowledge=knowledge,
        options={"language": "zh", "system_prompt": "Lean, terse."},
    )

    assert result.status == "ok", result.error
    assert result.text == fixed
    call = auditor.calls[0]
    assert call["prose"] == "The door opens."
    assert call["player_input"] == "I push the warehouse door open."
    assert call["language"] == "zh"
    assert call["tone_instructions"] == "Lean, terse."
    assert call["max_tokens"] >= 1600
    assert "warehouse door is iron" in call["world_context"]
    assert "INVENTORY: Iron Key" in call["world_context"]
    assert "Previous turn" in call["recent_scene"]


async def test_audit_failure_releases_the_original_prose():
    world, state, request, outcome, knowledge = _setup()
    auditor = RecordingAuditor(error=RuntimeError("auditor down"))
    narrator = LLMNarrator(ScriptedRouter(["The door opens."]), auditor=auditor)

    result = await narrator.narrate(request, outcome, state, world, knowledge=knowledge)

    assert result.status == "ok", result.error
    assert result.text == "The door opens."
    assert auditor.calls


async def test_audit_timeout_releases_the_original_prose(monkeypatch):
    monkeypatch.setenv("LUNAR_AUDIT_TIMEOUT_S", "0.02")
    world, state, request, outcome, knowledge = _setup()
    auditor = RecordingAuditor(delay=0.2)
    narrator = LLMNarrator(ScriptedRouter(["The door opens."]), auditor=auditor)

    result = await narrator.narrate(request, outcome, state, world, knowledge=knowledge)

    assert result.status == "ok", result.error
    assert result.text == "The door opens."


async def test_audit_switch_off_skips_the_reviewer(monkeypatch):
    monkeypatch.setenv("LUNAR_FEATURE_NARRATOR_AUDIT", "0")
    world, state, request, outcome, knowledge = _setup()
    auditor = RecordingAuditor(result=("should not be used", {}))
    narrator = LLMNarrator(ScriptedRouter(["The door opens."]), auditor=auditor)

    result = await narrator.narrate(request, outcome, state, world, knowledge=knowledge)

    assert result.status == "ok", result.error
    assert result.text == "The door opens."
    assert auditor.calls == []


async def test_empty_audit_output_releases_the_original_prose():
    world, state, request, outcome, knowledge = _setup()
    auditor = RecordingAuditor(result=("   ", {"verdict": "clean"}))
    narrator = LLMNarrator(ScriptedRouter(["The door opens."]), auditor=auditor)

    result = await narrator.narrate(request, outcome, state, world, knowledge=knowledge)

    assert result.status == "ok", result.error
    assert result.text == "The door opens."


async def test_bare_narrator_has_no_auditor_and_makes_one_call():
    world, state, request, outcome, _ = _setup()
    router = ScriptedRouter(["The door opens."])
    narrator = LLMNarrator(router)

    await narrator.narrate(request, outcome, state, world)

    assert len(router.calls) == 1


# ── context rendering ───────────────────────────────────────────────

def test_render_context_splits_canon_from_recent_history():
    _, _, _, _, knowledge = _setup()
    recent = render_recent_scene(knowledge)
    world_context = render_world_context(knowledge, ["LOCATION: The warehouse"])

    assert "Previous turn" in recent
    assert "warehouse door is iron" not in recent
    assert "warehouse door is iron" in world_context
    assert "ESTABLISHED FACTS" in world_context
    assert "LOCATION: The warehouse" in world_context
