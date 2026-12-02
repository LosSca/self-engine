"""One action pipeline for typed text, map clicks and the legacy chat surface.

The parser is deterministic and offline: it turns a short player utterance into
the same ActionRequest the structured API accepts. Only when the text cannot be
mapped at all may an optional intent advisor (an LLM) suggest a *candidate*
action, and even then the suggestion is re-validated against the same whitelist
and replayed through the rule engine - the model never writes state.

Bound campaigns are resolved against a world whose scenario_id matches the
campaign's scenario, so a scenario created in the UI keeps working without the
player having to bind a world manually.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.engines.action_registry import action_names, verb_table
from app.engines.event_engine import condition_holds, entity_item_count, entity_location
from app.models.game import ActionRequest, ActionResult, Condition, GameState, WorldDefinition
import logging
import sqlite3

from app.services import intent_advisor, starter_worlds, world_service
from app.services.rejection import rejection_message
from app.services.action_service import ActionService

logger = logging.getLogger(__name__)


def campaign_clock_paused(campaign_id: str) -> bool:
    """Whether the world clock of this campaign is frozen (player left)."""
    try:
        from app.api import routes_game

        return bool(routes_game.campaign_clock_paused(campaign_id))
    except Exception:  # noqa: BLE001 - no runtime means nothing is running
        return True


def _first_sentence(text: str, limit: int = 160) -> str:
    """First non-empty line of an opening narrative, trimmed for a summary."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line[:limit]
    return ""

from app.services.text_action_parser import (
    ParsedAction,
    _lang_key,
    TextActionParser,
)

class TextActionService:
    """Turn one utterance into exactly one committed, idempotent action."""

    def __init__(
        self,
        game_store,
        scenario_store=None,
        action_service: Optional[ActionService] = None,
        parser: Optional[TextActionParser] = None,
        advisor: Optional[intent_advisor.IntentAdvisor] = None,
    ):
        self.game_store = game_store
        self.scenario_store = scenario_store
        self.action_service = action_service or ActionService(
            game_store,
            clock_paused=lambda campaign_id: campaign_clock_paused(campaign_id),
        )
        self.parser = parser or TextActionParser()
        #: Optional LLM that may *suggest* a mapping when the parser finds none.
        #: Off unless ENGINE_INTENT_ADVISOR is set; even when on, its suggestion
        #: is re-parsed and re-validated, and the rule engine still decides.
        self.advisor = advisor

    # ---------------------------------------------------------------- binding
    def bindable_world(self, campaign_id: str) -> Optional[WorldDefinition]:
        """Return the world for a campaign, binding (or creating) one if needed.

        Resolution order, all deterministic:
        1. an already bound campaign keeps its world (never rebound here);
        2. a world authored for the campaign's scenario, in creation order;
        3. a starter world generated from the scenario itself.

        Step 3 is what keeps a brand new campaign inside the rules lane: without
        it the caller fell back to the legacy LLM session, whose state this
        store cannot see, so the two systems disagreed about the same player.
        """
        if self.game_store.get_state(campaign_id) is not None:
            return None
        if self.scenario_store is None:
            return None
        campaign = self.scenario_store.get_campaign(campaign_id)
        if campaign is None:
            return None
        for summary in self.game_store.list_worlds():
            if summary.get("scenario_id") != campaign.scenario_id:
                continue
            world = self.game_store.get_world(summary["world_id"])
            if world is not None:
                world_service.bind_world(self.game_store, campaign_id, world.world_id)
                return world
        return self._provision_starter_world(campaign_id, campaign)

    def _scenario_record(self, scenario_id: str):
        if self.scenario_store is None or not hasattr(self.scenario_store, "get_scenario"):
            return None
        try:
            return self.scenario_store.get_scenario(scenario_id)
        except Exception:  # noqa: BLE001 - a missing scenario falls back to defaults
            logger.warning("could not read scenario %s", scenario_id, exc_info=True)
            return None

    def _provision_starter_world(self, campaign_id: str, campaign) -> Optional[WorldDefinition]:
        """Create and bind a starter world for a campaign that has none.

        The document is generated as plain data and validated with the same
        `validate_world` any authored world goes through; an invalid document is
        never saved. A world id that already exists is skipped (never
        overwritten), and a campaign that already has state is left alone.
        """
        scenario = self._scenario_record(getattr(campaign, "scenario_id", ""))
        language = getattr(scenario, "language", "") or ""
        title = getattr(scenario, "title", "") or ""
        summary = (
            getattr(scenario, "description", "")
            or _first_sentence(getattr(scenario, "opening_narrative", ""))
            or ""
        )
        world_type = getattr(scenario, "world_type", "") or ""
        base_id = starter_worlds.starter_world_id(campaign_id)
        for attempt in range(0, 6):
            world_id = starter_worlds.alternate_world_id(base_id, attempt)
            if self.game_store.get_world(world_id) is not None:
                continue
            document = starter_worlds.build_world_document(
                scenario_id=getattr(campaign, "scenario_id", ""),
                world_id=world_id,
                title=title,
                summary=summary,
                language=language,
                world_type=world_type,
            )
            try:
                world = WorldDefinition(**document)
            except Exception:  # noqa: BLE001 - never bind an invalid generated world
                logger.error(
                    "generated starter world for campaign %s failed model validation",
                    campaign_id, exc_info=True,
                )
                return None
            errors = world_service.validate_world(world)
            if errors:
                logger.error(
                    "generated starter world for campaign %s is invalid: %s",
                    campaign_id, "; ".join(errors),
                )
                return None
            world_service.save_world(self.game_store, world)
            state = world_service.bind_world(self.game_store, campaign_id, world.world_id)
            logger.info(
                "campaign %s auto-bound generated starter world %s (%s)",
                campaign_id, world.world_id, world.name,
            )
            del state
            return world
        logger.error("no free starter world id for campaign %s", campaign_id)
        return None

    def _world_for_state(self, state: GameState, campaign_id: str) -> WorldDefinition:
        """The world a bound state points at; a starter world if it went missing.

        A state can outlive its world document (a world deleted while a campaign
        still points at it). Rather than failing the turn, the campaign keeps its
        progress and gets a freshly generated starter world of the same shape.
        """
        try:
            return world_service.get_world(self.game_store, state.world_id)
        except LookupError:
            logger.error(
                "campaign %s points at missing world %s; provisioning a starter",
                campaign_id, state.world_id,
            )
        campaign = (
            self.scenario_store.get_campaign(campaign_id)
            if self.scenario_store is not None else None
        )
        world = self._provision_starter_world(campaign_id, campaign) if campaign else None
        if world is None:
            raise LookupError(f"campaign '{campaign_id}' has no usable world")
        return world

    def ensure_state(self, campaign_id: str) -> GameState:
        state = self.game_store.get_state(campaign_id)
        if state is not None:
            return state
        self.bindable_world(campaign_id)
        state = self.game_store.get_state(campaign_id)
        if state is None:
            raise LookupError(
                f"campaign '{campaign_id}' has no bound world; bind one first"
            )
        return state

    # --------------------------------------------------------------- execute
    async def execute(
        self,
        campaign_id: str,
        text: str,
        request_id: Optional[str] = None,
        narrate: bool = True,
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        request_id = request_id or f"txt-{uuid.uuid4().hex}"
        replayed = self.game_store.get_request(request_id)
        if replayed is not None:
            return await self._replay_text(campaign_id, text, request_id, narrate, replayed)
        state = self.ensure_state(campaign_id)
        world = self._world_for_state(state, campaign_id)
        # 1) 确定性解析。2) 认不出来的句子先让可选顾问看一眼（它只能给一个
        # 候选动作 + 目标片段，仍然要过同一套解析与规则）。3) 顾问也给不出
        # 任何动作时，这句话仍然是一次「尝试」：规则记录尝试、花掉时间，但
        # 不改变任何状态。这样自由输入不会被当成错句，动作也不会被猜。
        parsed = self.parser.parse(text, world, state, improvise=False)
        advised = None
        # A rule is the cheapest and most honest reader. Only a sentence that no
        # rule could map ("蹲下来看看裂缝", "把门推开") is worth a model call: a
        # refusal from a real rule ("你拿不动月亮") is already an answer, and an
        # attempt (conf. improvised, only reachable with improvise=True) is what
        # happens when the model found nothing either.
        unmapped = parsed is None or not parsed.action
        if unmapped:
            # 1) the table the advisor fills: the same sentence in the same world
            #    is answered without a second model call.
            learned = self._recall_learned(text, world, state)
            if learned is not None:
                parsed = learned
            else:
                advised = await self._advise(text, world, state, campaign_id)
                if advised is not None:
                    parsed = advised
                else:
                    parsed = self.parser.parse(text, world, state)
        # 明确写了动词、只是目标不存在：仍然拒绝，并把现场能做什么写进
        # message（见 _reject_parse）。「明确动作不许被猜」这条不变量没变。
        if parsed is None or not parsed.action or parsed.confidence in _PARSE_FAILURES:
            return await self._reject_parse(campaign_id, request_id, text, state, parsed)
        request = ActionRequest(
            campaign_id=campaign_id,
            request_id=request_id,
            action=parsed.action,
            target_id=parsed.target_id,
            params={**parsed.params, "text": text},
            narrate=narrate,
        )
        result = await self.action_service.execute(request, on_delta=on_delta)
        return {
            "request_id": request_id,
            "status": result.status,
            "parsed": parsed.as_dict(),
            "result": json.loads(result.model_dump_json()),
        }

    async def _replay_text(
        self, campaign_id: str, text: str, request_id: str, narrate: bool, row: Dict[str, Any]
    ) -> Dict[str, Any]:
        payload = row["request"]
        current = self.game_store.get_state(campaign_id)
        if (
            row["campaign_id"] != campaign_id
            or payload.get("campaign_id") != campaign_id
            or payload.get("actor_id") != "player"
            or payload.get("actor_type", "player") != "player"
            or payload.get("params", {}).get("text") != text
        ):
            result = ActionResult(
                request_id=request_id,
                campaign_id=campaign_id,
                status="conflict",
                action="unknown",
                code="request_id_conflict",
                message="request_id was already used for a different campaign or payload",
                state_version=current.version if current is not None else 0,
                state=current,
            )
        elif payload.get("action") == "unknown":
            result = self.action_service._load_result(row)
            result.status = "duplicate"
            result.message = "duplicate request ignored; no side effects were applied"
            result.state_version = current.version if current is not None else row["state_version"]
            result.state = current
        else:
            request = ActionRequest.model_validate({**payload, "narrate": narrate})
            result = await self.action_service.execute(request)
        return {
            "request_id": request_id,
            "status": result.status,
            "parsed": None,
            "result": json.loads(result.model_dump_json()),
        }

    def _intent_router(self, campaign_id: str):
        """Router from the scenario's intent preset, or None to keep the global one."""
        if self.scenario_store is None:
            return None
        try:
            campaign = self.scenario_store.get_campaign(campaign_id)
            if campaign is None:
                return None
            config = self.scenario_store.get_play_config(campaign.scenario_id)
            preset = (
                self.scenario_store.get_model_preset(config.intent_preset_id)
                if config.intent_preset_id
                else None
            )
            if preset is None or preset.role not in ("intent", "any") or not preset.provider:
                return None
            from app.services.narrative_service import preset_router

            return preset_router(
                {"provider": preset.provider, "model": preset.model}
            )
        except Exception:  # noqa: BLE001 - advice is optional
            return None

    async def _advise(
        self, text: str, world: WorldDefinition, state: GameState, campaign_id: str
    ) -> Optional[ParsedAction]:
        """Second chance for an utterance the deterministic parser did not map.

        The suggestion is fed back through the same parser, so the model can
        only ever steer *which* verb table entry is tried - the resolution of
        the target, the preconditions and the effects stay in code.
        """
        envelope = _ENVELOPE.match((text or "").strip())
        mode = envelope[1].upper() if envelope else "DO"
        if mode not in ("DO", "SAY") or not intent_advisor.enabled():
            return None
        advisor = self.advisor
        router = self._intent_router(campaign_id) if advisor is not None else None
        if router is not None:
            advisor = intent_advisor.IntentAdvisor(router)
        if advisor is None:
            logger.info("intent advisor is enabled but not wired; keeping the rejection")
            return None
        extra = [
            {"name": action.id, "description": action.label or action.description}
            for action in getattr(world, "custom_actions", []) or []
        ]
        try:
            suggestion = await advisor.suggest(text, world, extra)
        except Exception as exc:  # noqa: BLE001 - advice must never break a turn
            logger.info("intent advisor failed: %s", exc)
            return None
        if suggestion is None or (mode == "SAY" and suggestion.action != "talk"):
            return None
        # The model names an action and the words it thinks name the target.
        # Rebuild a verb+target utterance from exactly those two pieces: the
        # parser then resolves the target against the real world, so an
        # invented target cannot survive and the verb table stays in charge.
        primary = _VERBS_PRIMARY.get(suggestion.action, "")
        candidate = f"{primary} {suggestion.fragment}".strip() if primary else ""
        if not candidate:
            return None
        parsed = self.parser.parse(candidate, world, state)
        if parsed is None or not parsed.action:
            return None
        if parsed.action != suggestion.action and suggestion.action != "custom":
            # The parser disagrees with the model about which verb this is. The
            # parser wins: it matched real words against the real verb table.
            logger.info(
                "intent advisor suggested %s, parser says %s; keeping the parser",
                suggestion.action,
                parsed.action,
            )
        parsed.note = (parsed.note + " " if parsed.note else "") + "intent advisor"
        if parsed.confidence not in _PARSE_FAILURES:
            parsed.confidence = "advised"
            # The model cost a call to read this sentence; the next identical
            # one in this world is answered from the table instead.
            self._remember_learned(text, world, suggestion, parsed)
        return parsed

    # ------------------------------------------------------------ intent memory
    def _scope_key(self, world: Optional[WorldDefinition]) -> str:
        """Learnings are shared by every campaign played in one world.

        "推开门" names a different door in a station and in a tavern, so the
        vocabulary is scoped to the world that taught it - not to the player
        and not to the campaign.
        """
        return str(getattr(world, "world_id", "") or "")

    def _remember_learned(
        self,
        text: str,
        world: Optional[WorldDefinition],
        suggestion: Any,
        parsed: ParsedAction,
    ) -> None:
        """Write one advisor reading down; never breaks the turn."""
        scope = self._scope_key(world)
        if not scope:
            return
        action = str(getattr(suggestion, "action", "") or parsed.action or "")
        if action == "custom":
            action = parsed.action
        fragment = str(getattr(suggestion, "fragment", "") or "")
        try:
            from app.db.intent_memory_store import IntentMemoryStore

            store = IntentMemoryStore()
            try:
                store.remember(
                    scope,
                    text,
                    action,
                    fragment,
                    lang=_lang_key(text),
                    confidence=float(getattr(suggestion, "confidence", 0.0) or 0.0),
                )
            finally:
                store.close()
        except Exception:  # noqa: BLE001 - learning must never break a turn
            logger.debug("intent memory write failed", exc_info=True)

    def _recall_learned(
        self, text: str, world: WorldDefinition, state: GameState
    ) -> Optional[ParsedAction]:
        """Answer an utterance from the table the advisor filled.

        Returns None when nothing is stored or the stored row no longer
        resolves against the current world - a renamed door or a removed item
        must fall through to the advisor, never echo a stale action.
        """
        scope = self._scope_key(world)
        if not scope:
            return None
        try:
            from app.db.intent_memory_store import IntentMemoryStore

            store = IntentMemoryStore()
            try:
                row = store.recall(scope, text, lang=_lang_key(text))
            finally:
                store.close()
        except Exception:  # noqa: BLE001 - a broken table must not block a turn
            logger.debug("intent memory read failed", exc_info=True)
            return None
        if not row:
            return None
        parsed = self._parse_learned(row, text, world, state)
        if parsed is None:
            logger.info(
                "learned intent no longer resolves (%s -> %s); asking again",
                str(row.get("phrase") or "")[:40],
                row.get("action"),
            )
        return parsed

    def _parse_learned(
        self, row: Dict[str, Any], text: str, world: WorldDefinition, state: GameState
    ) -> Optional[ParsedAction]:
        """Re-run the stored reading through the very same parser."""
        envelope = _ENVELOPE.match((text or "").strip())
        mode = envelope[1].upper() if envelope else "DO"
        action = str(row.get("action") or "")
        if mode == "SAY" and action != "talk":
            return None
        primary = _VERBS_PRIMARY.get(action, "")
        fragment = str(row.get("fragment") or "")
        candidate = f"{primary} {fragment}".strip() if primary else ""
        if not candidate:
            return None
        parsed = self.parser.parse(candidate, world, state)
        if parsed is None or not parsed.action or parsed.confidence in _PARSE_FAILURES:
            return None
        if action not in ("custom", parsed.action):
            # The verb table has the last word, exactly as with a fresh advice.
            logger.info("learned action %s parsed as %s; keeping the parser", action, parsed.action)
            return None
        parsed.note = (parsed.note + " " if parsed.note else "") + "intent memory"
        parsed.confidence = "advised"
        return parsed

    async def _reject_parse(
        self, campaign_id: str, request_id: str, text: str, state: GameState,
        parsed: Optional[ParsedAction] = None,
    ) -> Dict[str, Any]:
        from app.models.game import NarrativeResult

        # 没有叙事不等于没有反馈：玩家要么知道下一步能做什么，要么就会觉得
        # 「对话无响应」。提示必须用这个世界真实的出口/人物/物品来说话。
        world = self._world_for_state(state, campaign_id)
        message = rejection_message(
            world, state,
            text=text,
            note=parsed.note if parsed else "",
            code=(parsed.confidence if parsed else "unparsed_action"),
        )
        result = ActionResult(
            request_id=request_id,
            campaign_id=campaign_id,
            status="rejected",
            action=parsed.action if parsed else "unknown",
            actor_type="player",
            ok=False,
            code=parsed.confidence if parsed else "unparsed_action",
            message=message,
            state_version=state.version,
            state=state,
            narrative=NarrativeResult(status="skipped", error=message),
        )
        request_payload = {
            "campaign_id": campaign_id,
            "request_id": request_id,
            "action": result.action,
            "actor_id": "player",
            "actor_type": "player",
            "params": {**(parsed.params if parsed else {}), "text": text},
        }
        payload = json.loads(result.model_dump_json())
        try:
            self.game_store.record_request(
                campaign_id=campaign_id,
                request_id=request_id,
                request_payload=request_payload,
                status="rejected",
                result_payload=payload,
                state_version=state.version,
            )
        except sqlite3.IntegrityError:
            stored = self.game_store.get_request(request_id)
            if stored is None:
                raise
            return await self._replay_text(campaign_id, text, request_id, False, stored)
        return {
            "request_id": request_id,
            "status": "rejected",
            "parsed": parsed.as_dict() if parsed else None,
            "result": payload,
        }

from app.services.text_action_lexicon import (
    _VERBS_PRIMARY,
    _ENVELOPE,
)
from app.services.text_action_parser import (
    _PARSE_FAILURES,
    TextActionParser,
    ParsedAction,
)

#: Public alias: callers that must tell "the rules refused this" apart from
#: "the rules read it fine" (e.g. verifying a generated option) use this set.
PARSE_FAILURES = _PARSE_FAILURES
