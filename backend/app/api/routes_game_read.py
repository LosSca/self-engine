"""The read-only /api/game panels.

Every handler here is a GET and every one of them is a projection: the
scenario surface, the wizard state, the clock, the transcript, traces, the
journal, NPC minds, the character roster, memory crystals, inventory, and the
two graph reads. Nothing in this module writes state; the journal and
inventory reads keep their legacy GameSession fallback exactly as before.

The routes_game facade mounts this module's router without a prefix, so the
paths and methods are the ones the single file published.
"""
import logging
from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from app.api.routes_game_common import (
    NEO4J_ERRORS,
    _campaign_characters,
    _ensure_session,
    _event_store,
    _game_state_db_path,
    _get_graph_engine,
    _get_graphiti_engine,
    _load_player_character_for_campaign,
    _memory,
    _npc_mind_engine,
    _scenario_db_path,
    _sessions,
    _trace_store,
    campaign_clock_paused,
)
from app.db.game_state_store import GameStateStore
from app.db.scenario_store import ScenarioStore
from app.engines.journal_engine import JournalCategory
from app.services import compat_views
from app.services.retrieval.graph_query import build_graph_query
from app.services.scenario_interpolation import interpolate

logger = logging.getLogger(__name__)

router = APIRouter()


async def _fallback_graph_search(campaign_id: str, query: str, limit: int = 10) -> list[dict]:
    """Fallback keyword search over Neo4j world graph when Graphiti has no results."""
    graph = _get_graph_engine(campaign_id)
    if not graph:
        return []

    try:
        await graph.initialize()
        nodes = await graph.get_all_nodes()
        relationships = await graph.get_all_relationships()
    except (*NEO4J_ERRORS, AttributeError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        # The fallback exists because Graphiti had nothing; if it is down too the
        # panel shows no facts rather than failing the request.
        logger.warning("Fallback world graph search failed for campaign %s: %s", campaign_id, exc)
        return []

    term = query.strip().lower()
    if not term:
        return []

    node_lookup = {getattr(n, "id", ""): n for n in nodes}
    matched_nodes = []
    for node in nodes:
        name = str(getattr(node, "name", ""))
        attrs = getattr(node, "attributes", {}) or {}
        attr_text = " ".join(str(v) for v in attrs.values())
        haystack = f"{name} {attr_text}".lower()
        if term in haystack:
            matched_nodes.append(node)

    facts: list[dict] = []
    seen: set[str] = set()
    for node in matched_nodes:
        node_type = getattr(node, "node_type", None)
        node_type_value = node_type.value if hasattr(node_type, "value") else str(node_type or "NODE")
        node_fact = f"{getattr(node, 'name', 'Unknown')} [{node_type_value}]"
        if node_fact not in seen:
            facts.append({"fact": node_fact, "valid_at": None, "invalid_at": None})
            seen.add(node_fact)
            if len(facts) >= limit:
                break

        for rel in relationships:
            source = node_lookup.get(rel.get("source_id"))
            target = node_lookup.get(rel.get("target_id"))
            if not source or not target:
                continue
            if getattr(source, "id", None) != getattr(node, "id", None) and getattr(target, "id", None) != getattr(node, "id", None):
                continue

            rel_fact = (
                f"{getattr(source, 'name', 'Unknown')} "
                f"-{rel.get('rel_type', 'RELATED_TO')}-> "
                f"{getattr(target, 'name', 'Unknown')}"
            )
            if rel_fact in seen:
                continue

            facts.append({"fact": rel_fact, "valid_at": None, "invalid_at": None})
            seen.add(rel_fact)
            if len(facts) >= limit:
                break
        if len(facts) >= limit:
            break

    return facts[:limit]


@router.get("/{campaign_id}/scenario-view")
async def get_scenario_view(campaign_id: str):
    """Return the resolved per-campaign scenario surface (opening, tone, lore).

    Precedence for ``opening_narrative``:
      1. ``campaign.generated_opening`` if non-empty (AI-generated path).
      2. ``scenario.opening_narrative`` interpolated against setup_answers.
    """
    with ScenarioStore(_scenario_db_path()) as store:
        campaign = store.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")
        scenario = store.get_scenario(campaign.scenario_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="Scenario not found")

    answers = campaign.setup_answers or {}
    ctx_root = f"campaign:{campaign_id}"
    opening = campaign.generated_opening or interpolate(
        scenario.opening_narrative, answers, context=f"{ctx_root}:opening",
    )
    from app.api.routes_characters import _character_dict

    with ScenarioStore(_scenario_db_path()) as store:
        characters = [_character_dict(c) for c in store.list_characters(scenario.id)]
    # The character the player actually brought in, so the client can show the
    # same protagonist the narrator was told about.
    player_character = _load_player_character_for_campaign(campaign_id)

    return {
        "title": scenario.title,
        "language": scenario.language,
        "world_type": scenario.world_type,
        "characters": characters,
        "player_character": player_character or None,
        "opening_narrative": opening,
        "tone_instructions": interpolate(
            scenario.tone_instructions, answers, context=f"{ctx_root}:tone",
        ),
        "lore_text": interpolate(
            scenario.lore_text, answers, context=f"{ctx_root}:lore",
        ),
        "opening_mode": scenario.opening_mode,
        "has_generated_opening": bool(campaign.generated_opening),
        "combat_enabled": campaign.combat_enabled,
    }


@router.get("/{campaign_id}/setup-state")
async def get_setup_state(campaign_id: str):
    """Return the wizard state for a campaign: questions defined by the scenario,
    answers already saved, and whether the wizard still needs to run."""
    with ScenarioStore(_scenario_db_path()) as store:
        campaign = store.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")
        scenario = store.get_scenario(campaign.scenario_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="Scenario not found")

    questions = scenario.setup_questions or []
    answers = campaign.setup_answers or {}
    needs_setup = bool(questions) and not answers
    # Which character this campaign already plays. The wizard used to force the
    # picker on every entry; with this the client can start past a stage that
    # was answered once and stay on it only when the player asks to change.
    bound = getattr(campaign, "character_picks", None) or {}
    character_id = bound.get("character_id") if isinstance(bound, dict) else ""
    character_name = bound.get("name") if isinstance(bound, dict) else ""
    return {
        "questions": questions,
        "answers": answers,
        "needs_setup": needs_setup,
        "character_id": character_id or "",
        "character_name": character_name or "",
    }


@router.get("/{campaign_id}/clock")
async def get_campaign_clock(campaign_id: str):
    """Report the in-game clock, and whether it is running, paused or idle."""
    session = _sessions.get(campaign_id)
    paused = campaign_clock_paused(campaign_id)
    clock = None
    try:
        from app.engines.game_clock import Clock
        from app.db.game_state_store import GameStateStore

        with GameStateStore(_game_state_db_path(), migrate=False) as store:
            state = store.get_state(campaign_id)
        if state is not None:
            clock = Clock.from_state(state).to_dict()
    except Exception:  # noqa: BLE001 - the clock view is informational
        clock = None
    return {
        "campaign_id": campaign_id,
        "state": "paused" if paused and session is not None else (
            "running" if session is not None else "idle"
        ),
        "session_cached": session is not None,
        "clock_paused": paused,
        "clock": clock,
    }


@router.get("/{campaign_id}/history")
async def get_history(campaign_id: str):
    """The transcript: engine records for a bound campaign, legacy log otherwise."""
    with GameStateStore(_game_state_db_path()) as store:
        return {"messages": compat_views.timeline_messages(store, _event_store, campaign_id)}


@router.get("/{campaign_id}/traces")
async def get_traces(campaign_id: str, limit: int = 25):
    """Return persisted LLM call traces for the devtools panel."""
    try:
        return {"traces": _trace_store.get_recent(campaign_id, limit)}
    except (AttributeError, KeyError, TypeError, ValueError, OSError) as exc:
        logger.warning("Failed to load LLM traces for campaign %s: %s", campaign_id, exc)
        return {"traces": []}


@router.get("/{campaign_id}/journal")
async def get_journal(campaign_id: str, category: str | None = None):
    """Journal entries: derived from engine state, or the legacy journal.

    A bound campaign has no legacy journal to rebuild - the rules lane records
    domain events, not prose - so it gets a read-only projection of what the
    authoritative state proves. Reading no longer constructs a GameSession,
    which is what kept the retired lane alive for every page load.
    """
    with GameStateStore(_game_state_db_path()) as store:
        state = store.get_state(campaign_id)
        if state is not None:
            world = store.get_world(state.world_id)
            entries = compat_views.journal_entries(state, world)
            if category:
                entries = [entry for entry in entries if entry["category"] == category]
            return entries
    # Legacy campaigns keep the original live-session read: a rebuild would drop
    # entries logged in this process but not yet persisted.
    if category:
        try:
            cat = JournalCategory(category)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid journal category: {category}")
        journal = (_sessions.get(campaign_id) or _ensure_session(campaign_id))._journal
        entries = journal.get_by_category(campaign_id, cat)
    else:
        journal = (_sessions.get(campaign_id) or _ensure_session(campaign_id))._journal
        entries = journal.get_journal(campaign_id)
    return [asdict(e) for e in entries]


@router.get("/{campaign_id}/npc-minds")
async def get_npc_minds(campaign_id: str):
    """Stored NPC minds.

    Minds are written by the narrator side effect in both lanes, so this is a
    read of stored data, not a projection: it no longer builds a GameSession
    just to answer a panel.
    """
    return compat_views.npc_mind_rows(_npc_mind_engine(campaign_id).get_all_minds(campaign_id))


@router.get("/{campaign_id}/characters")
async def get_characters(campaign_id: str, q: str = ""):
    """List all known characters/entities for @-mention autocomplete.

    Returns NPCs from NpcMindEngine + entities from GraphEngine (if available).
    Optional query parameter `q` filters by substring match.
    """
    characters: list[dict] = []
    seen_names: set[str] = set()

    # NPCs from mind engine (primary source — has thoughts and aliases)
    for mind in _npc_mind_engine(campaign_id).get_all_minds(campaign_id):
        name_lower = mind.name.lower()
        if name_lower in seen_names:
            continue
        seen_names.add(name_lower)
        characters.append({
            "name": mind.name,
            "aliases": mind.aliases,
            "type": "NPC",
        })

    # Scenario character pack (authored portraits and roles)
    with ScenarioStore(_scenario_db_path()) as store:
        campaign = store.get_campaign(campaign_id)
        pack = store.list_characters(campaign.scenario_id) if campaign else []
    for character in pack:
        if character.name.lower() in seen_names:
            continue
        seen_names.add(character.name.lower())
        characters.append({
            "name": character.name,
            "aliases": [],
            "type": "PLAYER" if character.is_player else "NPC",
            "description": character.description,
            "portrait_url": character.portrait_url,
        })

    # Entities from graph engine (if available)
    session = _sessions.get(campaign_id)
    if session and hasattr(session, "_graph") and session._graph:
        try:
            nodes = await session._graph.get_all_nodes()
            for node in nodes:
                name_lower = node.name.lower()
                if name_lower in seen_names:
                    continue
                seen_names.add(name_lower)
                characters.append({
                    "name": node.name,
                    "aliases": [],
                    "type": node.node_type.value if hasattr(node.node_type, "value") else str(node.node_type),
                })
        except (AttributeError, TypeError, KeyError, OSError, RuntimeError) as exc:
            # Autocomplete is advisory: a graph outage drops the graph names but
            # must not drop the minds and the character pack collected above.
            logger.info("graph entities unavailable for %s: %s", campaign_id, exc)

    # Filter by query if provided
    if q:
        q_lower = q.lower()
        characters = [
            c for c in characters
            if q_lower in c["name"].lower()
            or any(q_lower in a.lower() for a in c.get("aliases", []))
        ]

    return characters


@router.get("/{campaign_id}/memory-crystals")
async def get_memory_crystals(campaign_id: str):
    """Crystal cards. Crystals live in the shared engine, not in a session."""
    return [
        {
            "tier": c.tier.value,
            "content": c.content,
            "event_count": c.event_count,
        }
        for c in _memory.get_crystals(campaign_id)
    ]


@router.get("/{campaign_id}/inventory")
async def get_inventory(campaign_id: str):
    """Authoritative inventory, projected into the panel's row shape."""
    with GameStateStore(_game_state_db_path()) as store:
        state = store.get_state(campaign_id)
        if state is not None:
            world = store.get_world(state.world_id)
            if world is None:
                raise HTTPException(status_code=404, detail="Bound world not found")
            return compat_views.inventory_rows(state, world)
    items = _ensure_session(campaign_id)._inventory.get_inventory(campaign_id)
    return [{"name": i.name, "category": i.category, "source": i.source, "status": i.status} for i in items]


@router.get("/{campaign_id}/graph-search")
async def graph_search(campaign_id: str, q: str = ""):
    """Relationship facts for a free-text question.

    The graph channel only matches on names it indexed, so the question is
    reduced to the entities it mentions before searching; passing the raw
    sentence is what made this channel miss almost everything.
    """
    if not q:
        return {"facts": []}
    known = [c["name"] for c in _campaign_characters(campaign_id, limit=24)]
    graph_query = build_graph_query(q, known)
    # Entity names are what the graph can actually match on; a sentence with no
    # recognised name keeps the raw text so the fallback scan still has input.
    q = " ".join(graph_query.entities) or q

    facts: list[dict] = []
    engine = _get_graphiti_engine()
    if engine:
        facts = await engine.search(campaign_id, q)

    if not facts:
        facts = await _fallback_graph_search(campaign_id, q)

    return {"facts": facts}


@router.get("/{campaign_id}/world-graph")
async def get_world_graph(campaign_id: str):
    try:
        engine = _get_graph_engine(campaign_id)
        if not engine:
            return {"nodes": [], "links": []}
        await engine.initialize()
        nodes = await engine.get_all_nodes()
        rels = await engine.get_all_relationships()
        return {
            "nodes": [
                {
                    "id": n.id,
                    "name": n.name,
                    "node_type": n.node_type.value,
                    "attributes": n.attributes,
                }
                for n in nodes
            ],
            "links": [
                {
                    "source": r["source_id"],
                    "target": r["target_id"],
                    "rel_type": r["rel_type"],
                    "strength": r["strength"],
                }
                for r in rels
            ],
        }
    except (*NEO4J_ERRORS, AttributeError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        logger.warning("Failed to fetch world graph for campaign %s: %s", campaign_id, exc)
        return {"nodes": [], "links": []}
