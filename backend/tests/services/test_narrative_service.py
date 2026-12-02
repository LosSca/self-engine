"""Narrator contract: settled facts in, prose out, never state changes."""
import asyncio
import json

import pytest

from app.models.game import ActionRequest, Effect, GameState, NarrativeResult, RuleOutcome, WorldDefinition
from app.services.narrative_service import LLMNarrator, TemplateNarrator
from app.services.world_service import build_initial_state
from tests.support import village_world


class StubRouter:
    """Stands in for LLMRouter.complete (which must never receive model=)."""

    def __init__(self, reply="The door swings open.", delay=0.0, error=None):
        self.reply = reply
        self.delay = delay
        self.error = error
        self.calls = []

    async def complete(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.reply


def _setup():
    world = village_world()
    state = build_initial_state(world, "camp-1")
    state.inventory = {"iron_key": 1}
    state.doors["warehouse_door"] = True
    state.quests["open_the_warehouse"].status = "completed"
    state.quests["open_the_warehouse"].objectives = {"find_key": 1, "open_door": 1}
    request = ActionRequest(
        campaign_id="camp-1", request_id="req-1", action="open", target_id="warehouse_door"
    )
    outcome = RuleOutcome(ok=True, code="door_unlocked", message="You unlock the door.")
    return world, state, request, outcome


async def test_llm_narrator_only_sends_committed_facts():
    world, state, request, outcome = _setup()
    router = StubRouter()
    narrator = LLMNarrator(router)

    result = await narrator.narrate(request, outcome, state, world)

    assert result.status == "ok"
    assert result.model == "llm"
    assert router.calls, "the narrator must call the router"
    kwargs = router.calls[0]["kwargs"]
    assert "model" not in kwargs, "LLMRouter picks the model itself"
    assert kwargs["max_tokens"] == narrator.max_tokens
    system, user = router.calls[0]["messages"]
    assert "already" in system["content"].lower(), "the engine verdict must be framed as past"
    assert "never invent" in system["content"].lower()
    facts = user["content"]
    assert "Settled game facts" in facts
    assert "Iron Key" in facts, "held items are shown by name"
    assert "warehouse door" in facts, "open doors are shown by name"
    assert "[completed]" in facts
    assert "door_unlocked" in facts


async def test_llm_narrator_strips_control_tags_from_prose():
    world, state, request, outcome = _setup()
    # The stub says "Before you open it, ..." on purpose: prose may mention an
    # action without claiming the rules handed anything out.
    router = StubRouter(reply="Before you open it, [ITEM_ADD:blessing_token|Blessing|Token] you listen.")
    result = await LLMNarrator(router).narrate(request, outcome, state, world)
    assert result.status == "ok", result.error
    assert "ITEM_ADD" not in result.text
    assert "Before you open it" in result.text


async def test_llm_narrator_times_out_without_touching_state():
    world, state, request, outcome = _setup()
    before = state.model_dump_json()
    router = StubRouter(delay=0.5)
    narrator = LLMNarrator(router, timeout=0.05)

    result = await narrator.narrate(request, outcome, state, world)

    assert result.status == "failed"
    assert "timed out" in result.error
    assert state.model_dump_json() == before


async def test_llm_narrator_reports_router_errors():
    world, state, request, outcome = _setup()
    router = StubRouter(error=RuntimeError("upstream 503"))
    result = await LLMNarrator(router).narrate(request, outcome, state, world)
    assert result.status == "failed"
    assert "upstream 503" in result.error


async def test_llm_narrator_rejects_empty_output():
    world, state, request, outcome = _setup()
    result = await LLMNarrator(StubRouter(reply="   ")).narrate(request, outcome, state, world)
    assert result.status == "failed"
    assert "empty" in result.error


async def test_template_narrator_is_deterministic_and_reads_facts():
    world, state, request, outcome = _setup()
    narrator = TemplateNarrator()
    first = await narrator.narrate(request, outcome, state, world)
    second = await narrator.narrate(request, outcome, state, world)
    assert first.status == "ok"
    assert first.model == "template"
    assert first.text == second.text
    assert "unlock the door" in first.text


async def test_template_narrator_reports_refusals_verbatim():
    world, state, request, _ = _setup()
    refusal = RuleOutcome(ok=False, code="door_locked", message="The door is locked.")
    result = await TemplateNarrator().narrate(request, refusal, state, world)
    assert result.status == "ok"
    assert result.text == "The door is locked."


async def test_language_is_per_call_not_shared_narrator_state():
    world, state, request, outcome = _setup()
    router = StubRouter()
    narrator = LLMNarrator(router, language="en")
    await narrator.narrate(request, outcome, state, world, options={"language": "zh"})
    await narrator.narrate(request, outcome, state, world)
    assert "Reply in zh " in router.calls[0]["messages"][0]["content"]
    assert "Reply in en " in router.calls[1]["messages"][0]["content"]
    assert narrator.language == "en"


@pytest.mark.parametrize("status", ["fired", "failed", "skipped"])
async def test_event_description_is_advisory_and_success_only(status):
    from app.models.game import EventExecution, GameEventDef

    world, state, request, outcome = _setup()
    description = "守门人的脚步声在雾里回响。"
    world.events = [GameEventDef(id="voice", name="Footsteps", description=description)]
    execution = EventExecution(event_id="voice", name="Footsteps", status=status)
    before = state.model_dump_json()
    template = await TemplateNarrator().narrate(request, outcome, state, world, [execution])
    router = StubRouter()
    await LLMNarrator(router).narrate(request, outcome, state, world, [execution])
    prompt = router.calls[0]["messages"][1]["content"]
    assert (description in template.text) == (status == "fired")
    assert (description in prompt) == (status == "fired")
    if status == "fired":
        facts = json.loads(prompt.split("Settled game facts (JSON):\n", 1)[1].split("\n\nAuthored", 1)[0])
        assert description not in json.dumps(facts, ensure_ascii=False)
        assert "background only" in prompt
        assert "never overrides the settled facts" in prompt
    assert state.model_dump_json() == before


def test_preset_router_builds_the_authored_provider_and_model():
    from app.services.narrative_service import preset_router
    from app.engines.llm_router import LLMProvider

    router = preset_router({"provider": "openai", "model": "gpt-test"})
    assert router is not None
    assert router.config.primary_provider == LLMProvider.OPENAI
    assert router.config.primary_model == "gpt-test"
    assert preset_router({"provider": "", "model": ""}) is None
    assert preset_router({"provider": "nope", "model": "x"}) is None


@pytest.mark.asyncio
async def test_narrator_prefers_the_scene_preset_router(monkeypatch):
    from app.services import narrative_service

    class Stub:
        def __init__(self):
            self.calls = []

        async def complete(self, messages, **kwargs):
            self.calls.append(kwargs)
            # End at a sentence boundary: this case is about route selection,
            # not the truncation repair pass.
            return "Preset prose."

    preset = Stub()
    default = Stub()
    monkeypatch.setattr(narrative_service, "preset_router", lambda options: preset)
    narrator = narrative_service.LLMNarrator(default, language="zh")
    result = await narrator.narrate(
        ActionRequest(campaign_id="c", request_id="r", action="look"),
        RuleOutcome(ok=True, message="ok"),
        GameState(campaign_id="c", world_id="w"),
        WorldDefinition(world_id="w", name="w", start_location_id="x"),
        options={"provider": "openai", "model": "gpt-test"},
    )
    assert result.status == "ok"
    assert result.text == "Preset prose."
    assert len(preset.calls) == 1 and not default.calls


@pytest.mark.asyncio
async def test_narrator_system_prompt_override_keeps_rules():
    router = StubRouter()
    narrator = LLMNarrator(router, language="zh")
    state = build_initial_state(village_world(), "c")
    result = await narrator.narrate(
        ActionRequest(campaign_id="c", request_id="r", action="look"),
        RuleOutcome(ok=True, message="ok"),
        state,
        village_world(),
        options={"system_prompt": "Use terse, cold prose."},
    )
    assert result.status == "ok"
    system = router.calls[-1]["messages"][0]["content"]
    assert system.startswith("Use terse, cold prose.")
    assert "Never invent item gains" in system


@pytest.mark.asyncio
async def test_summary_service_returns_bounded_text_and_fails_silently():
    from app.services.summary_service import summarize

    class Stub:
        def __init__(self, text):
            self.text = text

        async def complete(self, messages, **kwargs):
            return self.text

    long_text = "summary line " * 200
    result = await summarize(Stub(long_text), "[T1] recap")
    assert result and len(result) <= 1200
    assert await summarize(Stub(""), "[T1] recap") == ""
    assert await summarize(None, "[T1] recap") == ""

    class Broken:
        async def complete(self, messages, **kwargs):
            raise RuntimeError("down")

    assert await summarize(Broken(), "[T1] recap") == ""


@pytest.mark.asyncio
async def test_narrator_forwards_sillytavern_samplers():
    router = StubRouter()
    narrator = LLMNarrator(router, language="zh")
    state = build_initial_state(village_world(), "c")
    await narrator.narrate(
        ActionRequest(campaign_id="c", request_id="r", action="look"),
        RuleOutcome(ok=True, message="ok"),
        state,
        village_world(),
        options={
            "temperature": 0.5, "top_p": 0.9, "top_k": 60,
            "repetition_penalty": 1.1, "stop": ["\nUser:"],
        },
    )
    kwargs = router.calls[-1]["kwargs"]
    assert kwargs["temperature"] == 0.5
    assert kwargs["top_p"] == 0.9 and kwargs["top_k"] == 60
    assert kwargs["repetition_penalty"] == 1.1
    assert kwargs["stop"] == ["\nUser:"]


def _chinese_world() -> WorldDefinition:
    """The same demo village, authored in Chinese."""
    data = village_world().model_dump(mode="json")
    data["language"] = "zh"
    return WorldDefinition.model_validate(data)


async def test_template_narrator_speaks_the_world_language():
    world = _chinese_world()
    state = build_initial_state(world, "camp-zh")
    request = ActionRequest(campaign_id="camp-zh", request_id="zh-1", action="look")
    # No message and one committed effect: the prose has nothing to repeat, so
    # the sentence that comes back is entirely the narrator's own.
    outcome = RuleOutcome(
        ok=True,
        code="door_unlocked",
        message="",
        effects=[Effect(kind="move_player", target="forest_edge")],
    )

    result = await TemplateNarrator().narrate(request, outcome, state, world)

    assert result.status == "ok"
    assert "你来到" in result.text, result.text
    assert "You arrive" not in result.text


async def test_engine_hands_the_world_language_to_the_model():
    # The world document is the fallback source of the language: a scene that
    # never set one still gets prose in the language its author wrote.
    from app.services.action_service import ActionService

    world = _chinese_world()
    options = ActionService._language_option(world, None)
    assert options == {"language": "zh"}
    # An authored preset still wins over the world default.
    authored = ActionService._language_option(world, {"language": "en"})
    assert authored["language"] == "en"
    english = village_world()
    assert ActionService._language_option(english, None) == {}


async def test_engine_prose_never_carries_a_legacy_item_tag():
    from app.services.narrative_service import strip_prose_tags

    prose = "You take it. [ITEM_ADD:brass_key|key|picked up] The door waits."
    assert strip_prose_tags(prose) == "You take it. The door waits."
    # A normal bracketed aside is not a control tag and must survive.
    assert strip_prose_tags("(the wind drops)") == "(the wind drops)"

    world, state, request, outcome = _setup()
    router = StubRouter(reply="You listen. [ITEM_LOSE:iron_key] Nothing moves.")
    result = await LLMNarrator(router).narrate(request, outcome, state, world)
    assert result.status == "ok", result.error
    assert "ITEM_LOSE" not in result.text
    assert result.text == "You listen. Nothing moves."


# --- fallback prose ---------------------------------------------------------
#
# The fallback narration runs when the model is unavailable. It must carry what
# the rules already decided: a talk turn that loses the NPC's line reads as if
# nothing happened.

def _talk_world():
    from app.models.game import EntityDef, LocationDef, WorldDefinition

    return WorldDefinition(
        world_id="w1",
        name="环形站",
        language="zh",
        start_location_id="corridor",
        locations=[LocationDef(id="corridor", name="环形走廊", npc_ids=["traveler"])],
        entities=[
            EntityDef(
                id="traveler",
                name="旅人",
                location_id="corridor",
                dialogue=["这里以前是观星台。"],
            ),
        ],
    )


def test_talking_produces_a_line_in_the_fallback_narration():
    from app.engines.rules_engine import RulesEngine
    from app.services.narrative_service import render_fallback

    world = _talk_world()
    state = GameState(campaign_id="c1", world_id="w1", location_id="corridor")
    outcome = RulesEngine()._talk(world, state, "traveler", {})
    text = render_fallback(world, state, outcome, [])
    assert "观星台" in text, text
    assert "Nothing changes" not in text


def test_a_silent_person_still_gets_a_sentence():
    from app.engines.rules_engine import RulesEngine
    from app.services.narrative_service import render_fallback

    world = _talk_world()
    world.entities[0].dialogue = []
    state = GameState(campaign_id="c1", world_id="w1", location_id="corridor")
    outcome = RulesEngine()._talk(world, state, "traveler", {})
    text = render_fallback(world, state, outcome, [])
    assert "旅人" in text
