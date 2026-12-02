"""结算辅助：任务进度、效果拒绝、战斗回合与提交后的记账。"""

from __future__ import annotations

import sqlite3
from typing import Any, Callable, Dict, List, Optional
from app.db.game_state_store import GameStateStore, StateConflictError
from app.engines.event_engine import (
    Fact,
    apply_effects,
    condition_holds,
    entity_location,
    run_triggered_events,
)
from app.engines.quest_engine import advance_quests
from app.models.game import (
    ActionResult,
    ActionRequest,
    Condition,
    Effect,
    GameState,
    NarrativeResult,
    RuleOutcome,
    WorldDefinition,
)
from app.services.action_service_support import (
    _now,
    _settled_event_rows,
    logger,
    FACT_KINDS,
)


class ActionServiceEffectsMixin:
    async def record_quest_progress(
        self,
        campaign_id: str,
        action: str,
        target_id: str,
        request_id: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> ActionResult:
        """Commit facts an author asserted, through the normal write path.

        Debug tooling (a manual quest nudge, an author's simulation being
        promoted) needs to move the world forward without pretending a player
        performed a rules-checked action. It therefore skips the rule engine
        but keeps everything that makes the write trustworthy: the facts are
        ordinary validated facts, they settle through the same event/quest
        pipeline as a turn, the commit is one transaction against an expected
        version, the request row keeps it idempotent, and the narrated answer
        is generated afterwards from the committed state only.
        """
        fact_kind = FACT_KINDS.get(action)
        if fact_kind is None:
            raise ValueError(f"unsupported fact action '{action}'")
        amount = 1
        raw_amount = (params or {}).get("amount")
        if raw_amount is not None:
            try:
                amount = int(raw_amount)
            except (TypeError, ValueError):
                raise ValueError("amount must be an integer") from None
        if isinstance(raw_amount, bool):
            raise ValueError("amount must be an integer")
        if amount < 1 or amount > 100:
            raise ValueError("amount must be between 1 and 100")

        request = ActionRequest(
            campaign_id=campaign_id,
            request_id=request_id,
            # The request carries the fact being asserted, not a player verb:
            # this path cannot pretend a rules-checked action happened.
            action="custom",
            target_id=target_id,
            params={**dict(params or {}), "kind": action},
            narrate=False,
        )
        payload = self._payload(request)
        duplicate = self._replay(request, payload)
        if duplicate is not None:
            return duplicate

        state = self.store.get_state(campaign_id)
        if state is None:
            raise LookupError(
                f"campaign '{campaign_id}' has no game state; bind a world first"
            )
        world = self.store.get_world(state.world_id)
        if world is None:
            raise LookupError(
                f"world '{state.world_id}' for campaign '{campaign_id}' is missing"
            )
        new_state = state.model_copy(deep=True)
        if fact_kind == "quest_progress":
            # An objective is not advanced by a fact in this engine: the
            # `quest_progress` effect is what moves the counter (it is how a
            # configured event moves it too), so the tool reuses that effect
            # and only feeds the resulting fact into the quest/event lane.
            quest_id, _, objective_id = target_id.partition(":")
            progress_effect = Effect(
                kind="quest_progress", target=quest_id, value=objective_id, amount=amount
            )
            applied = apply_effects(new_state, world, [progress_effect])
            if not applied[0].ok:
                refused, _, _ = self._reject_effects(
                    request, payload, state, applied, record_rejection=True
                )
                return refused
            facts = [fact for item in applied for fact in item.facts]
        else:
            facts = [Fact(fact_kind, target_id)]
        # An authored fact is not a player attempt: events armed on the custom
        # verb fire, so a designer can hang a hook on "something was asserted"
        # without inventing a fake player action.
        outcome = RuleOutcome(
            ok=True,
            code="author_asserted",
            message=f"author asserted {action} {target_id}",
            effects=[],
            facts=[],
        )

        new_state, executions, quest_updates = self._settle_facts(
            world, new_state, request, facts,
            set(), set(), {}, set(),
        )
        new_state.version = state.version + 1
        new_state.turn = state.turn + 1
        new_state.updated_at = _now()

        result = ActionResult(
            **self._base(request),
            status="applied",
            ok=True,
            code=outcome.code,
            message=outcome.message,
            state_version=new_state.version,
            effects_applied=[],
            events_fired=executions,
            quests={qid: progress.status for qid, progress in new_state.quests.items()},
            state=new_state,
        )
        events: List[Dict[str, Any]] = [
            {
                "event_type": "debug.asserted",
                "payload": {
                    "action": action,
                    "target": target_id,
                    "amount": amount,
                    "fact": fact_kind,
                },
                "state_version": new_state.version,
            }
        ]
        events.extend(_settled_event_rows(executions, quest_updates, new_state.version))
        try:
            self.store.commit_action(
                campaign_id=campaign_id,
                request_id=request_id,
                request_payload=payload,
                status="applied",
                result_payload=result.model_dump(mode="json"),
                state=new_state,
                events=events,
                expected_version=state.version,
            )
        except sqlite3.IntegrityError:
            raced = self._replay(request, payload)
            if raced is None:
                raise
            return raced
        except StateConflictError as exc:
            return self._conflict(request, payload, exc)
        self._notify_settled(campaign_id, new_state, None)
        return result

    def _settle_facts(
        self,
        world: WorldDefinition,
        new_state: GameState,
        request: ActionRequest,
        facts: List[Fact],
        processed: set[str],
        forced: set[str],
        origins: dict,
        attempted_quests: set[str],
    ):
        """Run events and quests for one settled movement/action step."""
        executions = []
        quest_updates = []
        new_state, first_executions, event_facts = run_triggered_events(
            world, new_state, request.action, request.target_id, facts,
            processed=processed, forced=forced, origins=origins,
        )
        executions.extend(first_executions)
        new_state, updates, reward_facts = advance_quests(
            world, new_state, facts + event_facts, attempted=attempted_quests
        )
        quest_updates.extend(updates)
        for _ in range(len(world.events) + len(world.quests) + 1):
            if not reward_facts:
                break
            new_state, more_executions, event_facts = run_triggered_events(
                world, new_state, request.action, request.target_id,
                reward_facts, processed=processed, forced=forced, origins=origins,
            )
            executions.extend(more_executions)
            if not event_facts:
                break
            # Reward facts were consumed inside advance_quests; only events are new.
            new_state, more_updates, reward_facts = advance_quests(
                world, new_state, event_facts, attempted=attempted_quests
            )
            quest_updates.extend(more_updates)
        return new_state, executions, quest_updates

    def _reject_effects(
        self,
        request: ActionRequest,
        payload: Dict[str, Any],
        state: GameState,
        failed,
        record_rejection: bool,
    ) -> tuple[ActionResult, GameState, List[Dict[str, Any]]]:
        result = ActionResult(
            **self._base(request),
            status="rejected",
            ok=False,
            code="effect_failed",
            message=failed[0].error,
            state_version=state.version,
            state=state,
        )
        if record_rejection:
            try:
                self.store.record_request(
                    campaign_id=request.campaign_id,
                    request_id=request.request_id,
                    request_payload=payload,
                    status="rejected",
                    result_payload=result.model_dump(mode="json"),
                    state_version=state.version,
                )
            except sqlite3.IntegrityError:
                raced = self._replay(request, payload)
                if raced is None:
                    raise
                return raced, state, []
        return result, state, []

    @staticmethod
    def _combat_round(
        request: ActionRequest,
        state: GameState,
        new_state: GameState,
        applied,
    ) -> Optional[Dict[str, Any]]:
        """Describe the deterministic combat turn this request resolved.

        The round record is built from settled state, so it can be stored in
        the same transaction as the change it describes and replayed verbatim
        on a duplicate request.
        """
        if request.action not in ("attack", "defend", "flee"):
            return None
        target_id = request.target_id or str(state.combat.get("target_id") or "")
        before = state.combatants.get(target_id)
        after = new_state.combatants.get(target_id)
        return {
            "round": int(new_state.flags.get("combat_round", 0) or 0),
            "action": request.action,
            "target_id": target_id,
            "target_hp_before": before.hp if before else None,
            "target_hp_after": after.hp if after else None,
            "target_alive": after.alive if after else None,
            "player_hp_before": state.flags.get("player_hp"),
            "player_hp_after": new_state.flags.get("player_hp"),
            "player_defeated": bool(new_state.flags.get("player_defeated")),
            "in_combat": bool(new_state.combat.get("active")),
            "facts": [fact.kind for item in applied for fact in item.facts],
        }

    def _record_narrated_turn(
        self,
        state: GameState,
        campaign: Dict[str, Any],
    ) -> Optional[str]:
        """Store the recap and the narration outcome of a turn that is durable.

        This runs after the commit, which is the first moment both facts exist:
        the prose that the recap quotes, and whether the narrator managed to
        write it. Neither may change the version - the rules already decided the
        turn - so they are appended to the committed row instead of re-committed.

        A failure here costs only the recap and the debug trace: the turn itself
        stays applied and the caller keeps its answer.
        """
        recap = campaign.get("recap") or ""
        try:
            self.store.record_turn_outcome(
                campaign_id=campaign["campaign_id"],
                request_id=campaign["request_id"],
                events=list(campaign["events"]),
                recap=recap,
            )
        except Exception:  # noqa: BLE001 - presentation is not worth a 500
            logger.debug(
                "turn outcome record failed for %s", campaign["campaign_id"], exc_info=True
            )
            return None
        if not recap:
            return None
        # The caller holds the pre-append state, so hand back the recap it now
        # has in the database instead of making it re-read the row.
        return "\n".join(p for p in ((state.summary or ""), recap) if p)

    def _notify_settled(
        self, campaign_id: str, state: GameState, narrative: NarrativeResult
    ) -> None:
        """Hand a committed turn to external mirrors (knowledge graph, logs).

        This runs after the transaction, so a mirror that is down or slow can
        never roll a turn back; failures are reported to the sink itself.
        """
        if self.settled_sink is None:
            return
        try:
            self.settled_sink(campaign_id, state, narrative)
        except Exception:  # noqa: BLE001 - mirrors are best effort
            logger.warning("settled sink failed for %s", campaign_id, exc_info=True)
