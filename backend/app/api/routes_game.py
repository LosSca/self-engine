"""The /api/game facade: the write endpoints, and where the router is assembled.

The lane is split by concern:

* routes_game_stream - one streamed turn at POST /api/game/action, plus the
  SSE frame protocol every frame on that lane obeys;
* routes_game_read - the read-only panels, one GET each;
* routes_game_common - the process-wide stores, engines and the helpers all
  of them share.

What stays here is every route that writes: pause/resume, the campaign
settings toggle, the wizard answers and the opening generator, traces,
rewind, NPC minds, timeskip, inventory changes and crystallization. The
streamed turn is mounted first and the reads next, which is the order the
single file declared them in; FastAPI matches in declaration order.

The moved names are re-exported at the bottom, so callers that reach into this
module (main.py takes _llm/apply_model_policy, routes_engine_actions takes
_game_state_db_path/_llm, text_action_service calls campaign_clock_paused)
keep working unchanged.
"""
import logging
from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api import routes_game_read, routes_game_stream
from app.api.routes_game_common import (
    _context_window_quietly,
    _event_store,
    _game_state_db_path,
    _journal_for,
    _memory,
    _load_scenario_for_campaign,
    _npc_mind_engine,
    _plot_generator,
    _scenario_db_path,
    _trace_store,
    _world_reactor,
)
from app.db.event_store import EventType
from app.db.game_state_store import GameStateStore
from app.db.scenario_store import ScenarioStore
from app.engines.inventory_engine import InventoryEngine
from app.engines.llm_router import LLMConfig, LLMRouter
from app.engines.memory_engine import CrystalTier
from app.engines.opening_generator import format_setup_lines, generate_opening
from app.services import compat_views

logger = logging.getLogger(__name__)

router = APIRouter()

# The streamed turn, then the read-only panels; the write routes below follow
# them in the order the single module declared. Neither sub-router carries a
# prefix of its own - main.py mounts this router under /api/game.
router.include_router(routes_game_stream.router)
router.include_router(routes_game_read.router)


class SettingsRequest(BaseModel):
    provider: str = "deepseek"
    model: str = "deepseek-v4-flash"
    temperature: float = 0.85
    max_tokens: int = 2000


class GenerateRequest(BaseModel):
    type: str  # "npc", "event", "plot"
    language: str = "en"


class TimeskipRequest(BaseModel):
    seconds: int


class NpcMindUpdateRequest(BaseModel):
    thoughts: dict[str, str]  # {thought_key: value}


class InventoryActionRequest(BaseModel):
    name: str
    action: str  # "use" or "discard"


class SetupAnswer(BaseModel):
    var_name: str
    resolved_prompt: str = ""
    type: str  # "text" | "choice"
    value: str
    description: str = ""


class SetupAnswersRequest(BaseModel):
    answers: dict[str, SetupAnswer]


class CampaignSettingsRequest(BaseModel):
    combat_enabled: bool


async def _maybe_generate_opening(
    campaign_id: str,
    setup_payload: dict,
) -> str | None:
    """If the scenario opts into AI openings, generate one and persist it.

    Returns the generated text on success, ``None`` if the scenario is in
    fixed mode or generation failed (the caller falls back to the static
    template). Any LLM failure is logged but never raised — players should
    not be blocked by an outage at session start.
    """
    import time

    with ScenarioStore(_scenario_db_path()) as store:
        campaign = store.get_campaign(campaign_id)
        if not campaign:
            return None
        scenario = store.get_scenario(campaign.scenario_id)
    if not scenario or scenario.opening_mode != "ai":
        return None

    lines = format_setup_lines(setup_payload, scenario.setup_questions)
    router_ = LLMRouter(LLMConfig())
    t0 = time.monotonic()
    try:
        text = await generate_opening(
            language=scenario.language,
            tone=scenario.tone_instructions,
            lore=scenario.lore_text,
            character_setup_lines=lines,
            director_note=scenario.ai_opening_directive,
            router=router_,
        )
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        # The opening is generated once; a failed generation falls back to the
        # authored template instead of blocking the campaign.
        logger.warning(
            "AI opening generation failed for campaign %s (%s) — falling back to template",
            campaign_id, exc,
        )
        return None

    duration_ms = int((time.monotonic() - t0) * 1000)
    if not text:
        return None

    with ScenarioStore(_scenario_db_path()) as store:
        store.update_generated_opening(campaign_id, text)

    try:
        _event_store.append(
            campaign_id=campaign_id,
            event_type=EventType.AI_OPENING_GENERATED,
            payload={
                "char_count": len(text),
                "model": router_.config.primary_model,
                "duration_ms": duration_ms,
            },
            narrative_time_delta=0,
            location="meta",
            entities=[],
        )
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Could not log AI_OPENING_GENERATED event: %s", exc)
    return text


@router.post("/{campaign_id}/pause")
async def pause_campaign(campaign_id: str):
    """Pause a campaign: the player has left, so nothing advances.

    The flag lives on the campaign's game state, which is what the rules lane
    reads before it advances the clock. Nothing is ever computed from
    wall-clock time, so there is no offline catch-up to undo on resume.
    """
    with GameStateStore(_game_state_db_path()) as store:
        store.set_clock_paused(campaign_id, True)
    return {"status": "ok", "campaign_id": campaign_id, "paused": True}


@router.post("/{campaign_id}/resume")
async def resume_campaign(campaign_id: str):
    """Resume a campaign exactly where the player left it.

    The state is read back from the database rather than carried in memory,
    which is what makes "no offline time passed" true by construction.
    """
    with GameStateStore(_game_state_db_path()) as store:
        store.set_clock_paused(campaign_id, False)
    return {"status": "ok", "campaign_id": campaign_id, "paused": False}


@router.patch("/{campaign_id}/settings")
async def update_campaign_settings(campaign_id: str, req: CampaignSettingsRequest):
    """Persist campaign-level toggles (e.g. combat mode on/off)."""
    with ScenarioStore(_scenario_db_path()) as store:
        ok = store.update_combat_enabled(campaign_id, req.combat_enabled)
    if not ok:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"status": "ok", "combat_enabled": req.combat_enabled}


def _bind_world_for_play(campaign_id: str) -> None:
    """Answering the wizard is where play starts.

    Bind (or provision) the campaign's world right here, so the play screen
    opens on the engine lane with a real state - otherwise the first screen is
    an empty room with no committed item positions, and the player has to make
    one blind move before anything sensible is offered. When a world is
    already bound bindable_world returns None and nothing happens.
    """
    try:
        from app.api.routes_engine_state import _get_store as _get_game_store
        from app.services.text_action_service import TextActionService

        game_store = _get_game_store()
        try:
            with ScenarioStore(_scenario_db_path()) as scenario_store:
                TextActionService(
                    game_store, scenario_store=scenario_store
                ).bindable_world(campaign_id)
        finally:
            game_store.close()
    except Exception:  # noqa: BLE001 - a bind failure must not lose the answers
        logger.warning(
            "could not bind a world for campaign %s after setup",
            campaign_id,
            exc_info=True,
        )


@router.post("/{campaign_id}/setup-answers")
async def save_setup_answers(campaign_id: str, req: SetupAnswersRequest):
    """Persist the wizard answers and refresh the active session so the
    CHARACTER SETUP block is injected on the next action."""
    payload = {k: v.model_dump() for k, v in req.answers.items()}
    with ScenarioStore(_scenario_db_path()) as store:
        ok = store.update_setup_answers(campaign_id, payload)
    if not ok:
        raise HTTPException(status_code=404, detail="Campaign not found")

    generated = await _maybe_generate_opening(campaign_id, payload)
    if payload:
        # An empty answer set keeps the wizard open, so it must not start play.
        _bind_world_for_play(campaign_id)

    return {
        "status": "ok",
        "answers": payload,
        "generated_opening": generated or "",
    }


@router.post("/{campaign_id}/regenerate-opening")
async def regenerate_opening(campaign_id: str):
    """Re-roll the AI-generated opening for an as-yet-untouched campaign.

    Locked once any narrator turn exists for the campaign — re-rolling the
    opening mid-story would break the AI's history continuity.
    """
    with ScenarioStore(_scenario_db_path()) as store:
        campaign = store.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")
        scenario = store.get_scenario(campaign.scenario_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="Scenario not found")
    if scenario.opening_mode != "ai":
        raise HTTPException(
            status_code=400,
            detail="Scenario is not in AI opening mode.",
        )

    existing = _event_store.get_by_type(campaign_id, EventType.NARRATOR_RESPONSE)
    if existing:
        raise HTTPException(
            status_code=409,
            detail="Cannot re-roll the opening after the story has begun.",
        )

    generated = await _maybe_generate_opening(campaign_id, campaign.setup_answers or {})
    if not generated:
        raise HTTPException(
            status_code=502,
            detail="Opening generation failed. Try again or check API keys.",
        )

    return {"status": "ok", "opening_narrative": generated}


@router.delete("/{campaign_id}/traces")
async def delete_traces(campaign_id: str):
    """Delete all persisted LLM call traces for a campaign."""
    return {"deleted": _trace_store.delete_for_campaign(campaign_id)}


@router.post("/{campaign_id}/rewind")
async def rewind(campaign_id: str):
    """Legacy rewind must not diverge a bound campaign's chat from engine state."""
    with GameStateStore(_game_state_db_path()) as store:
        if store.get_state(campaign_id) is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Engine campaigns cannot use legacy rewind. Use the authorized "
                    "debug rollback endpoint /api/v1/campaigns/"
                    f"{campaign_id}/rollback (requires ENGINE_DEBUG_TOOLS)."
                ),
            )
    deleted = _event_store.delete_last_pair(campaign_id)
    if deleted == 0:
        raise HTTPException(status_code=404, detail="No actions to rewind")

    # Same projection as GET /history, so the two can never disagree.
    with GameStateStore(_game_state_db_path()) as store:
        messages = compat_views.timeline_messages(store, _event_store, campaign_id)
    return {"messages": messages, "deleted": deleted}


@router.delete("/{campaign_id}/npc-minds/{npc_name}")
async def delete_npc_mind(campaign_id: str, npc_name: str):
    """Delete an NPC mind from memory and event store."""
    deleted = _npc_mind_engine(campaign_id).delete_mind(campaign_id, npc_name)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"NPC '{npc_name}' not found")
    _event_store.delete_npc_thoughts(campaign_id, npc_name)
    return {"status": "deleted", "name": npc_name}


@router.put("/{campaign_id}/npc-minds/{npc_name}")
async def update_npc_mind(campaign_id: str, npc_name: str, req: NpcMindUpdateRequest):
    """Update thoughts for an NPC mind."""
    engine = _npc_mind_engine(campaign_id)
    mind = None
    for key, value in req.thoughts.items():
        mind = engine.update_thought(campaign_id, npc_name, key, value)
    if not mind:
        raise HTTPException(status_code=404, detail=f"NPC '{npc_name}' not found")
    # Persist updated thoughts to event store
    thoughts_dict = {k: t.value for k, t in mind.thoughts.items()}
    _event_store.upsert_npc_thought(campaign_id, mind.name, thoughts_dict, mind.aliases)
    return mind.to_dict()


@router.post("/{campaign_id}/crystallize")
async def crystallize_memory(campaign_id: str):
    crystal = await _memory.crystallize(campaign_id, CrystalTier.SHORT)
    return {
        "tier": crystal.tier.value,
        "content": crystal.content,
        "event_count": crystal.event_count,
    }


@router.post("/{campaign_id}/generate")
async def generate_content(campaign_id: str, req: GenerateRequest):
    world_ctx = _context_window_quietly(campaign_id)
    if req.type == "npc":
        npc = await _plot_generator.generate_npc(world_ctx, language=req.language)
        return asdict(npc)
    elif req.type == "event":
        total_time = _event_store.get_total_narrative_time(campaign_id)
        event = await _plot_generator.generate_random_event("current", world_ctx, total_time, language=req.language)
        return asdict(event)
    elif req.type == "plot":
        arc = await _plot_generator.generate_plot_arc(world_ctx, language=req.language)
        return {"text": arc}
    return {"error": "Unknown type"}


@router.post("/{campaign_id}/inject-npc-seed")
async def inject_npc_seed(campaign_id: str, req: GenerateRequest):
    """Generate an NPC for this campaign and add it to the character pack.

    It used to sit in the legacy session as a pending seed that the next chat
    turn introduced. That lane is gone, so the generated NPC now lands in the
    campaign run's character pack: the characters panel lists it and the
    engine lane can put it on stage like any author-written NPC.
    """
    with ScenarioStore(_scenario_db_path()) as store:
        campaign = store.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")
        scenario_id = campaign.scenario_id
        known_names = {c.name for c in store.list_characters(scenario_id)}

    world_ctx = _context_window_quietly(campaign_id)
    existing_names = [
        m.name for m in _npc_mind_engine(campaign_id).get_all_minds(campaign_id)
    ]
    npc = await _plot_generator.generate_npc(
        world_ctx, language=req.language, existing_npc_names=existing_names,
    )
    if npc is None:
        raise HTTPException(
            status_code=502,
            detail="NPC generation failed. Try again or check API keys.",
        )
    npc_data = asdict(npc)
    if npc.name in known_names:
        return {"status": "exists", "npc": npc_data}
    description = "\n".join(
        part for part in (
            npc_data.get("personality", ""),
            f"Goal: {npc_data['goal']}" if npc_data.get("goal") else "",
            f"Secret: {npc_data['secret']}" if npc_data.get("secret") else "",
            npc_data.get("appearance", ""),
        ) if part
    )
    with ScenarioStore(_scenario_db_path()) as store:
        character = store.add_character(
            scenario_id=scenario_id,
            name=npc.name,
            role="npc",
            description=description,
        )
    return {"status": "added", "npc": npc_data, "character_id": character.id}


@router.post("/{campaign_id}/timeskip")
async def timeskip(campaign_id: str, req: TimeskipRequest):
    _event_store.append(
        campaign_id=campaign_id,
        event_type=EventType.TIMESKIP,
        payload={"seconds": req.seconds},
        narrative_time_delta=req.seconds,
        location="world",
        entities=[],
    )
    world_ctx = _context_window_quietly(campaign_id)
    _tone, scenario_language, _opening = _load_scenario_for_campaign(campaign_id)
    world_changes = await _world_reactor.process_tick(
        campaign_id=campaign_id,
        narrative_seconds=req.seconds,
        world_context=world_ctx,
        language=scenario_language,
    )
    if world_changes:
        _event_store.append(
            campaign_id=campaign_id,
            event_type=EventType.WORLD_TICK,
            payload={"text": world_changes},
            narrative_time_delta=0,
            location="world",
            entities=[],
        )
        try:
            await _journal_for(campaign_id).evaluate_and_log(campaign_id, world_changes)
        except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
            logger.warning("Failed to log timeskip world changes into journal: %s", exc)
    return {"summary": world_changes or "Time passes quietly."}


@router.post("/{campaign_id}/inventory")
async def update_inventory(campaign_id: str, req: InventoryActionRequest):
    with GameStateStore(_game_state_db_path()) as store:
        if store.get_state(campaign_id) is not None:
            raise HTTPException(
                status_code=409,
                detail="Bound campaigns must use the rules action endpoint to change inventory",
            )
    # Unbound campaigns only: bound ones returned 409 above and go through the
    # rules engine, so a session's own inventory view is not involved.
    if req.action == "use":
        InventoryEngine(event_store=_event_store).use_item(campaign_id, req.name)
    elif req.action == "discard":
        InventoryEngine(event_store=_event_store).lose_item(campaign_id, req.name)
    return {"status": "ok"}


# --- Re-exports ---------------------------------------------------------
#
# The split must stay invisible to every existing importer, so the names that
# used to live here are plain pass-throughs to the module that now owns them.
# Names the routes above use are already imported at the top; only the rest
# are repeated here.
from app.api.routes_game_common import (  # noqa: E402  (re-export after registration)
    NEO4J_ERRORS,
    _agent_telemetry_store,
    _agents,
    _api_key_configured,
    _attach_memory_layers,
    _campaign_characters,
    _combat,
    _get_graph_engine,
    _get_graphiti_engine,
    _graph_engines,
    _llm,
    _load_knowledge_context_for_campaign,
    _load_player_character_for_campaign,
    _load_setup_answers_for_campaign,
    _load_story_cards_for_campaign,
    _load_world_for_campaign,
    _narrator,
    _record_agent_call,
    apply_model_policy,
    build_graph_channel,
    campaign_clock_paused,
)
from app.api.routes_game_read import _fallback_graph_search  # noqa: E402
from app.api.routes_game_stream import (  # noqa: E402
    PlayerActionRequest,
    RulesLaneUnavailable,
    _CONTROL_EVENT,
    _NARRATIVE_EVENT,
    _build_advisor,
    _knowledge_provider_for,
    _mirror_unified_turn,
    _next_step_suggestions,
    _sse_control,
    _sse_event,
    _sse_text,
    _unified_event_stream,
    _unified_narrator,
    _unified_service,
)
