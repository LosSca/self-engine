"""Process-wide state and helpers shared by the three /api/game route modules.

The routes were split by concern - a streamed turn in routes_game_stream, the
read-only panels in routes_game_read, and the writes plus the router
registration in the routes_game facade - but they all run on one set of
singletons: the event and trace stores, the model router the settings panel
drives, the engine instances, and the cache of legacy GameSession objects.
_sessions is why the backend has to run as a single process, so it must stay
one object rather than one per module.

Importing this module has the side effects the single file had: the two SQLite
stores open, the provider keys from settings are copied into os.environ for
litellm, and the optional memory layers are attached.

No route is registered here. The routes_game facade re-exports these names, so
importing them from app.api.routes_game keeps working.
"""
import logging
import os

from app.config import settings

from app.db.event_store import EventStore, EventType
from app.db.game_state_store import GameStateStore
from app.db.scenario_store import ScenarioStore
from app.db.trace_store import TraceStore
from app.engines.agent_router import AgentRuntime
from app.engines.combat_engine import CombatEngine
from app.engines.inventory_engine import InventoryEngine
from app.engines.journal_engine import JournalEngine
from app.engines.llm_router import (
    LLMConfig,
    LLMProvider,
    LLMRouter,
    custom_route_available,
)
from app.engines.memory_engine import MemoryEngine
from app.engines.narrator_engine import NarratorEngine
from app.engines.npc_mind_engine import NpcMindEngine
from app.engines.plot_generator import PlotGenerator
from app.engines.world_reactor import WorldReactor
from app.services.game_session import GameSession

logger = logging.getLogger(__name__)


# Ensure API keys from config are available in os.environ for litellm
if not os.environ.get("ANTHROPIC_API_KEY") and settings.anthropic_api_key:
    os.environ["ANTHROPIC_API_KEY"] = settings.anthropic_api_key
if not os.environ.get("DEEPSEEK_API_KEY") and settings.deepseek_api_key:
    os.environ["DEEPSEEK_API_KEY"] = settings.deepseek_api_key
if not os.environ.get("OPENAI_API_KEY") and settings.openai_api_key:
    os.environ["OPENAI_API_KEY"] = settings.openai_api_key


_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_event_store = EventStore(os.environ.get("EVENT_DB_PATH", os.path.join(_BACKEND_DIR, "events.db")))
_trace_store = TraceStore(os.environ.get("LLM_TRACE_DB_PATH", os.path.join(_BACKEND_DIR, "traces.db")))
_llm = LLMRouter(LLMConfig())
# Selection state for the custom OpenAI-compatible endpoint: the settings panel
# picks the model, the .env holds the base URL and key. Stored so a restart-free
# switch survives an unrelated /api/settings POST.
_custom_model: str | None = None

# Secondary calls (audit, memory, journal, combat, NPCs, plot, opening) run on a
# cheaper model than the narrative call.
_OPENAI_MODEL = "gpt-5.6-sol"
_AUXILIARY_MODELS = {
    LLMProvider.ANTHROPIC: "claude-sonnet-5",
    LLMProvider.DEEPSEEK: "deepseek-v4-flash",
    LLMProvider.OPENAI: _OPENAI_MODEL,
    # The local NInfer server exposes a single model; auxiliary calls reuse it.
    LLMProvider.LOCAL: settings.local_llm_model,
}


def apply_model_policy(provider: LLMProvider, model: str) -> None:
    """Narrative runs on `model`; everything else on the provider's auxiliary model.

    A custom OpenAI-compatible endpoint is the one case where the caller names a
    model the built-in table has never heard of: there the chosen model serves
    both the narrative and the auxiliary role, because guessing an "auxiliary
    tier" for somebody else's catalogue is worse than paying for the same model.
    """
    global _custom_model
    if provider == LLMProvider.OPENAI and custom_route_available():
        chosen = (model or _custom_model or settings.custom_llm_model or "").strip()
        if chosen:
            _custom_model = chosen
        narrative_model = _custom_model or _OPENAI_MODEL
        auxiliary_model = narrative_model
    else:
        narrative_model = _OPENAI_MODEL if provider == LLMProvider.OPENAI else model
        auxiliary_model = _AUXILIARY_MODELS.get(provider, narrative_model)
    _llm.config.primary_provider = provider
    _llm.config.primary_model = auxiliary_model
    _llm.config.orchestrator_model = narrative_model


_narrator = NarratorEngine(llm=_llm)
# Role routing for every model call made from the play loop. Telemetry lands in
# the game-state database (falling back to the scenario database), so the dev
# panel can show which model answered, how long it took and why it failed.
# The store is resolved lazily on first use: the play-loop database may not
# exist yet at import time.
_memory = MemoryEngine(event_store=_event_store, llm=_llm)


def _attach_memory_layers() -> None:
    """Give the memory engine its optional fact store and NPC minds.

    Both are optional by design: `MEMORY_FACTS_ENABLED=0` (or a memory.db that
    cannot be opened) leaves the engine exactly as it was before this existed,
    and the play loop never fails because a derived index is missing.
    """
    if os.environ.get("MEMORY_FACTS_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    try:
        from app.db.memory_fact_store import MemoryFactStore, default_db_path

        _memory.set_fact_store(MemoryFactStore(default_db_path()))
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        logger.info("structured fact layer unavailable: %s", exc)
    try:
        from app.engines.npc_mind_engine import NpcMindEngine

        _memory.set_mind_store(NpcMindEngine(llm=_llm))
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        logger.info("NPC belief layer unavailable: %s", exc)


_attach_memory_layers()
_world_reactor = WorldReactor(llm=_llm)
_combat = CombatEngine(llm=_llm)
_plot_generator = PlotGenerator(llm=_llm)


_sessions: dict[str, GameSession] = {}

#: Telemetry lives in the play-loop database that actually exists on this host.
_telemetry_store = None


def _record_agent_call(**fields):
    """Persist one agent call; telemetry must never break a turn."""
    try:
        store = _agent_telemetry_store()
        if store is not None:
            store.record_agent_call(**fields)
    except Exception:  # noqa: BLE001 - observability is not a game rule
        logger.debug("agent call not recorded", exc_info=True)


def _agent_telemetry_store():
    """A store that can record agent calls, opened lazily and kept open.

    The scenario database is always present (it holds the campaign), while the
    game-state database only appears once a campaign has been bound; either can
    answer the query, so the first one that opens wins.
    """
    global _telemetry_store
    if _telemetry_store is None:
        for factory in (lambda: ScenarioStore(_scenario_db_path()), lambda: GameStateStore(_game_state_db_path())):
            try:
                store = factory()
            except Exception:  # noqa: BLE001 - telemetry is optional
                continue
            if hasattr(store, "record_agent_call"):
                _telemetry_store = store
                break
    return _telemetry_store


_agents = AgentRuntime(_llm, record=_record_agent_call)



_graph_engines: dict = {}


def _scenario_db_path() -> str:
    """Resolve the scenario database per request so tests and env changes apply."""
    return os.environ.get("SCENARIO_DB_PATH", os.path.join(_BACKEND_DIR, "scenarios.db"))


def _load_story_cards_for_campaign(campaign_id: str):
    """Look up the scenario_id from the campaign and load its story cards."""
    try:
        store = ScenarioStore(_scenario_db_path())
        # Find the campaign's scenario_id
        conn = store._conn
        row = conn.execute(
            "SELECT scenario_id FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if not row:
            return []
        scenario_id = row[0]
        return store.get_story_cards(scenario_id)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Could not load story cards for campaign %s: %s", campaign_id, exc)
        return []


def _load_knowledge_context_for_campaign(campaign_id: str) -> str:
    """Assemble authored world knowledge for the narrator prompt (best effort).

    Knowledge is configuration, not game state: the live narration loop may
    read it but never let it decide facts. A failure here must never block
    play, so every error degrades to "no knowledge".
    """
    try:
        with ScenarioStore(_scenario_db_path()) as store:
            campaign = store.get_campaign(campaign_id)
            if not campaign:
                return ""
            scenario_id = campaign.scenario_id
            entries = store.list_knowledge(scenario_id)
            config = store.get_play_config(scenario_id)
        if not entries:
            return ""
        from app.models.knowledge import LAYER_LABELS
        from app.services.knowledge_service import build_context

        focus: list[str] = []
        try:
            from app.engines.event_engine import condition_holds, entity_location
            from app.models.game import Condition

            with GameStateStore(_game_state_db_path()) as game_store:
                bound_state = game_store.get_state(campaign_id)
                bound_world = (
                    game_store.get_world(bound_state.world_id) if bound_state else None
                )
            if bound_state is not None and bound_state.location_id:
                focus.append(bound_state.location_id)
                if bound_world is not None:
                    for entity in bound_world.entities:
                        if entity.kind == "object":
                            continue
                        if entity_location(bound_state, bound_world, entity.id) != bound_state.location_id:
                            continue
                        if condition_holds(
                            bound_state, bound_world,
                            Condition(kind="entity_alive", target=entity.id),
                        ):
                            focus.append(entity.id)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:  # focus is advisory
            logger.info("knowledge focus unavailable: %s", exc)
            focus = []
        # The graph lane is offered, not assumed: it needs a live Graphiti, a
        # campaign id and a scene to reduce to entities. Without them the
        # pipeline runs lexically and records nothing. The scene text here is
        # the focus roster (place + entities on stage), which is exactly what
        # the graph indexes on.
        context = build_context(
            entries,
            mode=config.mode,
            max_depth=config.max_depth,
            scenario_id=scenario_id,
            focus=focus or None,
            budget_chars=config.context_budget_chars,
            campaign_id=campaign_id,
            graph_retriever=build_graph_channel if focus else None,
        )
        blocks = context.prompt_blocks()
        if not blocks:
            return ""
        lines = []
        for block in blocks:
            label = LAYER_LABELS.get(block["layer"], block["layer"])
            lines.append(f"[{label}] {block['title']}\n{block['content']}")
        return "\n\n".join(lines)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Could not load world knowledge for campaign %s: %s", campaign_id, exc)
        return ""


def _load_scenario_for_campaign(campaign_id: str):
    """Load scenario tone, language, and opening narrative for a campaign."""
    try:
        store = ScenarioStore(_scenario_db_path())
        conn = store._conn
        row = conn.execute(
            "SELECT s.tone_instructions, s.language, s.opening_narrative "
            "FROM scenarios s JOIN campaigns c ON c.scenario_id = s.id "
            "WHERE c.id=?",
            (campaign_id,),
        ).fetchone()
        if not row:
            return "", "en", ""
        return row[0] or "", row[1] or "en", row[2] or ""
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Could not load scenario for campaign %s: %s", campaign_id, exc)
        return "", "en", ""


def _load_setup_answers_for_campaign(campaign_id: str) -> dict:
    """Load setup wizard answers persisted for the campaign (empty if none)."""
    try:
        with ScenarioStore(_scenario_db_path()) as store:
            campaign = store.get_campaign(campaign_id)
        return campaign.setup_answers if campaign else {}
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Could not load setup answers for campaign %s: %s", campaign_id, exc)
        return {}


def _load_player_character_for_campaign(campaign_id: str) -> dict:
    """Load the library character the player brought into this campaign.

    The character is authored outside the world, so the campaign only stores
    the picks (character id / look). Returns an empty dict when nothing was
    picked, which keeps the prompt exactly as it was before.
    """
    try:
        with ScenarioStore(_scenario_db_path()) as store:
            campaign = store.get_campaign(campaign_id)
            if not campaign:
                return {}
            picks = campaign.character_picks or {}
            character = store.get_character(picks.get("character_id") or "")
            if not character:
                return {}
            look = store.get_look(picks.get("look_id") or "")
            if look is None:
                look = character.look_for(
                    picks.get("outfit") or "", picks.get("expression") or "",
                )
            return {
                "id": character.id,
                "name": picks.get("name") or character.name,
                "role": character.role,
                "description": character.description,
                "portrait_url": character.portrait_url,
                "outfit": look.outfit if look else picks.get("outfit", ""),
                "expression": look.expression if look else picks.get("expression", ""),
                "image_url": look.image_url if look else "",
            }
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Could not load player character for %s: %s", campaign_id, exc)
        return {}


def _journal_for(campaign_id: str) -> JournalEngine:
    """The journal that belongs to this campaign's session.

    Journals are per-session now (``JournalEngine`` keys by campaign, but a shared
    instance was still one mutable object behind every request). Reads stay pure:
    a rebuild would drop entries logged in this process but not yet persisted.
    """
    return _ensure_session(campaign_id)._journal

def _npc_mind_engine(campaign_id: str) -> NpcMindEngine:
    """The mind engine holding `campaign_id`'s minds, rebuilt from stored thoughts.

    The panel endpoints used to reach through a live GameSession for this. A mind
    engine is just a dict of minds plus an LLM handle, and every thought is
    persisted as an NPC_THOUGHT event, so a panel can rebuild the same state
    without constructing the retired session.
    """
    session = _sessions.get(campaign_id)
    if session is not None:
        return session._npc_minds
    engine = NpcMindEngine(llm=_llm)
    latest: dict[str, dict] = {}
    for event in _event_store.get_by_type(campaign_id, EventType.NPC_THOUGHT):
        name = event.payload.get("name", "")
        if name:
            latest[name] = event.payload
    for name, payload in latest.items():
        mind = engine._ensure_mind(campaign_id, name)
        for alias in payload.get("aliases", []):
            if alias.lower() not in [a.lower() for a in mind.aliases]:
                mind.aliases.append(alias)
        for key, raw in payload.get("thoughts", {}).items():
            value = raw.get("value") if isinstance(raw, dict) else raw
            if value:
                mind.set_thought(
                    key,
                    str(value),
                    current_turn=int(raw.get("created_at_turn", 0) or 0) if isinstance(raw, dict) else 0,
                )
    return engine


def _ensure_session(campaign_id: str) -> GameSession:
    """Get or create a GameSession, ensuring all in-memory state is rebuilt.

    This is used by GET endpoints that need rebuilt data (NPC minds, journal,
    crystals, inventory) without requiring a player action first.
    """
    if campaign_id in _sessions:
        return _sessions[campaign_id]

    tone, language, opening = _load_scenario_for_campaign(campaign_id)
    story_cards = _load_story_cards_for_campaign(campaign_id)
    setup_answers = _load_setup_answers_for_campaign(campaign_id)
    knowledge_context = _load_knowledge_context_for_campaign(campaign_id)
    combat_enabled = True
    # If the campaign has an AI-generated opening, prefer it over the
    # scenario template — that's the text the player saw in the UI.
    try:
        with ScenarioStore(_scenario_db_path()) as _store:
            _campaign = _store.get_campaign(campaign_id)
        if _campaign:
            if _campaign.generated_opening:
                opening = _campaign.generated_opening
            combat_enabled = _campaign.combat_enabled
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Could not load campaign metadata for %s: %s", campaign_id, exc)
    graph = _get_graph_engine(campaign_id)
    graphiti = _get_graphiti_engine()
    if graphiti:
        _memory.set_graphiti(graphiti)

    _sessions[campaign_id] = GameSession(
        campaign_id=campaign_id,
        scenario_tone=tone,
        language=language,
        narrator=_narrator,
        memory=_memory,
        world_reactor=_world_reactor,
        # Per-campaign engines. JournalEngine keys its journals by
        # campaign_id, NpcMindEngine its minds by campaign_id and
        # InventoryEngine is a thin event-store view, so sharing one instance
        # across campaigns was "safe" only because nothing ever keyed them by
        # anything but the campaign - a shared mutable singleton that is one
        # forgotten prefix away from mixing two players' state. They cost
        # nothing to build, so each session gets its own.
        journal=JournalEngine(llm=_llm, event_store=_event_store),
        event_store=_event_store,
        combat_engine=_combat,
        graph_engine=graph,
        npc_minds=NpcMindEngine(llm=_llm),
        graphiti_engine=graphiti,
        plot_generator=_plot_generator,
        inventory_engine=InventoryEngine(event_store=_event_store),
        opening_narrative=opening,
        story_cards=story_cards,
        setup_answers=setup_answers,
        player_character=_load_player_character_for_campaign(campaign_id),
        combat_enabled=combat_enabled,
        knowledge_context=knowledge_context,
        knowledge_provider=lambda: _load_knowledge_context_for_campaign(campaign_id),
        agents=_agents,
    )
    return _sessions[campaign_id]


_graphiti_engine = None


def _get_graphiti_engine():
    global _graphiti_engine
    if _graphiti_engine is not None:
        return _graphiti_engine
    try:
        from app.engines.graphiti_engine import GraphitiEngine
        _graphiti_engine = GraphitiEngine(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password)
        return _graphiti_engine
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        logger.info("Graphiti not available, running without temporal graph: %s", exc)
        return None


def _sqlite_graph_engine():
    """The graph backend that needs no Neo4j: the SQLite fact store itself.

    Returns None when the structured fact layer is off, so the knowledge path
    runs lexically exactly as it did before this existed.
    """
    fact_store = getattr(_memory, "fact_store", None)
    if fact_store is None:
        return None
    try:
        from app.services.retrieval.sqlite_graph import SqliteGraphEngine, graph_channel_enabled

        if not graph_channel_enabled():
            return None
        return SqliteGraphEngine(fact_store)
    except (ImportError, RuntimeError, ValueError, TypeError, KeyError, LookupError, OSError) as exc:
        logger.info("SQLite graph engine unavailable: %s", exc)
        return None


def build_graph_channel(campaign_id: str, scene_text: str, known_names):
    """The graph retrieval channel for one scene, or None.

    This is the caller the retrieval pipeline was missing: `RetrievalService`
    has always had a `graph` slot, but nothing ever filled it, so the multi-hop
    relationship channel was dead code on the live path. It is injected rather
    than imported by `knowledge_service` so that module keeps importing neither
    Neo4j nor an async driver.

    Returns None when there is no graph to ask - an unconfigured Graphiti, an
    empty campaign id - so `build_context` simply runs lexically.
    """
    if not campaign_id or not str(scene_text or "").strip():
        return None
    engine = _get_graphiti_engine()
    if engine is None:
        engine = _sqlite_graph_engine()
    if engine is None:
        return None
    from app.services.retrieval.graph_query import build_graph_query
    from app.services.retrieval.graph_retriever import GraphRetriever, SyncGraphAdapter

    query = build_graph_query(scene_text, list(known_names or ()))
    return SyncGraphAdapter(GraphRetriever(engine, campaign_id, known_names=list(known_names or ())), query)


def _context_window_quietly(campaign_id: str) -> str:
    """Build the world-memory window, tolerating a store that cannot be read.

    Generation endpoints and timeskip treat memory as enrichment: on a fresh
    or unreadable event store the turn still has to run, so the window just
    comes back empty instead of turning the request into a 500.
    """
    try:
        return _memory.build_context_window(campaign_id)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.warning("world memory window unavailable for %s: %s", campaign_id, exc)
        return ""


def _game_state_db_path() -> str:
    return os.environ.get(
        "GAME_STATE_DB_PATH", os.path.join(_BACKEND_DIR, "game_state.db")
    )


def _api_key_configured(provider: LLMProvider) -> bool:
    if provider == LLMProvider.LOCAL:
        return bool(settings.local_llm_api_key or os.environ.get("LOCAL_LLM_API_KEY"))
    if provider == LLMProvider.DEEPSEEK:
        return bool(settings.deepseek_api_key or os.environ.get("DEEPSEEK_API_KEY"))
    if provider == LLMProvider.OPENAI:
        return bool(settings.openai_api_key or os.environ.get("OPENAI_API_KEY"))
    return bool(settings.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY"))


def _campaign_characters(campaign_id: str, limit: int = 8) -> list[tuple[str, str]]:
    """(name, entity id) for characters the player could address right now.

    Sources, in order: NPC minds (they only exist once the scene introduced
    them), the campaign's authored cast, then graph entities. Every layer is
    optional — a missing store just narrows the list.
    """
    people: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(value: object) -> None:
        name = value if isinstance(value, str) else getattr(value, "name", None)
        text = (name or "").strip() if isinstance(name, str) else ""
        if not text or text.casefold() in seen:
            return
        seen.add(text.casefold())
        entity_id = getattr(value, "entity_id", None) or getattr(value, "id", None) or ""
        people.append((text, entity_id if isinstance(entity_id, str) else ""))

    # Minds are rebuilt from stored thoughts, so this works without a session.
    try:
        for mind in _npc_mind_engine(campaign_id).get_all_minds(campaign_id):
            add(mind)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        logger.debug("NPC minds unavailable for %s: %s", campaign_id, exc)

    try:
        with ScenarioStore(_scenario_db_path()) as store:
            campaign = store.get_campaign(campaign_id)
            pack = store.list_characters(campaign.scenario_id) if campaign else []
        for character in pack:
            add(character)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Scenarios unavailable for %s: %s", campaign_id, exc)

    try:
        graph = _get_graph_engine(campaign_id)
        if graph:
            # The rule world already knows which people are in the room; the
            # graph is a fallback for campaigns that predate it.
            for node in getattr(graph, "nodes", {}).values() if isinstance(getattr(graph, "nodes", None), dict) else []:
                add(node)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("Graph entities unavailable for %s: %s", campaign_id, exc)

    return people[:limit]


def _load_world_for_campaign(campaign_id: str):
    """The rules world a campaign is bound to, or None when it has none.

    Worlds live in the game store, not on the scenario (the scenario only
    carries prose), so this reads the campaign state first and then the world
    it points at.
    """
    try:
        with GameStateStore(_game_state_db_path()) as game_store:
            state = game_store.get_state(campaign_id)
            if state is None or not getattr(state, "world_id", ""):
                return None
            return game_store.get_world(state.world_id)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        logger.debug("campaign world unavailable for %s: %s", campaign_id, exc)
        return None


def _neo4j_error_types() -> tuple[type[BaseException], ...]:
    """The driver's own failure hierarchy, so a Neo4j outage is not an OSError.

    `ServiceUnavailable` -> `DriverError` -> `GqlError` -> `Exception`: none of
    them derive from `OSError`, so a narrowed handler written with "network-ish"
    builtins silently misses an offline graph server. `GqlError` is the common
    base of both driver errors and server errors. The lookup happens once, at
    import, when the driver is installed.
    """
    try:
        from neo4j.exceptions import GqlError
    except ImportError:  # pragma: no cover - driver is a hard dependency
        return ()
    return (GqlError,)


NEO4J_ERRORS = _neo4j_error_types()


def _get_graph_engine(campaign_id: str):
    """Get or create a GraphEngine for the given campaign."""
    if campaign_id in _graph_engines:
        return _graph_engines[campaign_id]
    try:
        from app.engines.graph_engine import GraphEngine
        engine = GraphEngine(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password, campaign_id)
        _graph_engines[campaign_id] = engine
        return engine
    except (*NEO4J_ERRORS, ImportError, OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        logger.info("GraphEngine not available for campaign %s: %s", campaign_id, exc)
        return None


def campaign_clock_paused(campaign_id: str) -> bool:
    """Whether this campaign's world clock is frozen.

    A campaign with no cached session counts as paused: if nobody is playing
    it, nothing in it moves. This is the single predicate the rules pipeline
    consults before it lets a turn advance the clock.
    """
    session = _sessions.get(campaign_id)
    if session is None:
        return True
    return bool(getattr(session, "paused", False))
