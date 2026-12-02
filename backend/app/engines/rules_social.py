"""Dialogue, choice and improvised-action rules.

Part of the deterministic rule evaluator: (world, state, action) -> RuleOutcome.
Rules never mutate state and never call a model, so the same inputs always
produce the same decision.
"""
from __future__ import annotations

import hashlib
import random
from typing import Any, Dict, List, Optional, Tuple

from app.engines.action_registry import get_action
from app.engines.event_engine import condition_holds, entity_item_count, entity_location
from app.engines import game_clock
from app.models.game import (
    CombatantState,
    Condition,
    DoorDef,
    Effect,
    EntityDef,
    GameState,
    ItemDef,
    LocationDef,
    RuleOutcome,
    WorldDefinition,
)


class SocialRules:
    """Dialogue, choice and improvised-action rules."""

    def _talk(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
        *,
        auto: bool = False,
    ) -> RuleOutcome:
        locations = self._locations(world)
        loc = locations.get(state.location_id)
        if loc is None:
            return RuleOutcome(
                ok=False,
                code="unknown_location",
                message=f"The current location '{state.location_id}' is not defined.",
            )
        entities = {entity.id: entity for entity in world.entities}
        present = self._entities_present(world, state)
        legacy_names = [npc for npc in loc.npc_ids if npc not in entities]
        if target_id:
            entity = entities.get(target_id)
            if entity is None:
                if target_id in loc.npc_ids:
                    return RuleOutcome(
                        ok=True,
                        code="talked",
                        message=(
                            f"你和{target_id}说了几句。"
                            if self._is_chinese(world)
                            else f"You talk to {target_id}."
                        ),
                    )
                return RuleOutcome(
                    ok=False,
                    code="nobody_here",
                    message="There is nobody here by that name to talk to.",
                )
            if not self._entity_here(state, world, entity):
                if auto:
                    # Reached from the unnamed-talk fallback, where the person
                    # was picked from this very room: a placement that disagrees
                    # must not turn the turn into a recursion or a refusal.
                    # Answering "you spoke" is the honest bound.
                    return RuleOutcome(
                        ok=True,
                        code="talked",
                        message=(
                            f"你和{entity.name}说了几句。"
                            if self._is_chinese(world)
                            else f"You talk to {entity.name}."
                        ),
                    )
                return RuleOutcome(
                    ok=False,
                    code="entity_not_here",
                    message=self._someone_not_here(entity, world, state),
                )
            if entity.kind == "object":
                return RuleOutcome(
                    ok=False,
                    code="unsupported_target_kind",
                    message=(
                        f"{entity.name}不会说话。"
                        if self._is_chinese(world)
                        else f"{entity.name} cannot talk."
                    ),
                )
            if not self._entity_alive(state, world, entity.id):
                return RuleOutcome(
                    ok=False,
                    code="entity_dead",
                    message=f"{entity.name} is beyond conversation.",
                )
            record = state.entities.get(entity.id)
            index = 0
            if record is not None:
                stored = record.flags.get("dialogue_index", 0)
                index = int(stored) if isinstance(stored, (int, float)) else 0
            line = (
                entity.dialogue[index % len(entity.dialogue)]
                if entity.dialogue
                else ""
            )
            message = (
                f'{entity.name}: "{line}"'
                if line
                else (
                    f"你和{entity.name}说了几句。"
                    if self._is_chinese(world)
                    else f"You talk to {entity.name}."
                )
            )
            effects = (
                [Effect(kind="advance_dialogue", target=entity.id)]
                if entity.dialogue
                else []
            )
            return RuleOutcome(
                ok=True, code="talked", message=message, effects=effects
            )
        names = [entity.name for entity in present] + legacy_names
        if not names:
            return RuleOutcome(
                ok=False,
                code="nobody_here",
                message=(
                    "这里一个人也没有。"
                    if self._is_chinese(world)
                    else "There is nobody here to talk to."
                ),
            )
        # Speaking without naming anyone still reaches whoever is in the room.
        # A player who types speech has already chosen to speak; answering with
        # "you can talk to X" while nothing happens reads as a dead turn, and it
        # is exactly the hint a rejection offered. When several people are here
        # the sentence itself usually names one (the parser resolves it before
        # the rule sees it), so this only picks an unambiguous room.
        #
        # `auto` marks this second entry so that _talk's "named but not here"
        # branch re-raises the original refusal instead of handing the turn to
        # itself and recursing on the same id.
        if len(present) == 1 and entities.get(present[0].id) is not None:
            return self._talk(world, state, present[0].id, params, auto=True)
        return RuleOutcome(
            ok=True,
            code="talk_available",
            message="You can talk to: " + ", ".join(names) + ".",
        )

    def _choose(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        pending = state.pending_choice
        if pending is None:
            return RuleOutcome(
                ok=False, code="no_pending_choice",
                message="There is no choice waiting to be resolved.",
            )
        option_ids = {option.get("id") for option in pending.options}
        if not target_id or target_id not in option_ids:
            return RuleOutcome(
                ok=False, code="invalid_choice",
                message="That option is not part of the pending choice.",
            )
        return RuleOutcome(
            ok=True, code="chosen",
            message="You make your choice.",
            effects=[
                Effect(kind="resolve_choice", target=pending.choice_id, value=target_id)
            ],
        )

    #: Verbs that mean "find out": an attempt that uses one of these, in a room
    #: with nobody to react, is a search and should turn something up.
    _SEARCH_MARKERS = (
        "打听", "寻找", "寻找线索", "搜索", "搜查", "翻找", "查看", "检查",
        "观察", "询问", "调查", "研究", "辨认", "听听", "看看",
        "search", "look for", "inspect", "check", "examine", "investigate",
        "ask", "listen", "study", "scan",
    )


    def _improvise_reveals(
        self,
        world: WorldDefinition,
        state: GameState,
        text: str,
    ) -> str:
        """What an unscripted search turns up in this room.

        The engine may not invent knowledge - but it already knows plenty the
        player has not been told: which door here is locked, what opens it,
        which quest is open. Naming the single most useful of those is a real
        gain for the player and adds no new facts about the world.
        """
        zh = self._is_chinese(world)
        lowered = (text or "").lower()
        if not any(marker in lowered for marker in self._SEARCH_MARKERS):
            return ""
        lead = self._most_useful_lead(world, state)
        if not lead:
            return ""
        return (
            f"你打听出：{lead}" if zh else f"You turn up: {lead}"
        )


    def _most_useful_lead(
        self, world: WorldDefinition, state: GameState
    ) -> str:
        """The one thing worth telling the player, in plain words.

        Ordered by how much it unblocks: a locked door here that the player
        can already open, then a locked door here at all, then the open quest's
        next objective, then the room's description. Only facts the world
        already contains are candidates.
        """
        zh = self._is_chinese(world)
        here_id = state.location_id
        doors = [d for d in world.doors if d.location_id == here_id]
        items = {item.id: item for item in world.items}
        for door in doors:
            if self._door_is_open(state, door):
                continue
            key = items.get(getattr(door, "key_item_id", None) or "")
            if key is None:
                continue
            if state.inventory.get(key.id, 0) > 0:
                return (
                    f"{door.name}锁着，你身上就有{key.name}。"
                    if zh
                    else f"the {door.name} is locked, and you are carrying the {key.name}."
                )
        for door in doors:
            if self._door_is_open(state, door):
                continue
            key = items.get(getattr(door, "key_item_id", None) or "")
            if key is not None:
                where = state.item_locations.get(key.id)
                here = where == here_id
                if zh:
                    lead = f"{door.name}锁着，需要{key.name}。"
                    if here:
                        lead += "它就在这儿。"
                    return lead
                return f"the {door.name} is locked; it needs the {key.name}."
        for quest in world.quests:
            # Progress lives in state.quests (QuestProgress.status); there is no
            # quests_completed field on GameState, and reading one raised
            # AttributeError on every improvised action.
            progress = state.quests.get(quest.id)
            if not quest.enabled or (progress is not None and progress.status in ("completed", "failed")):
                continue
            for objective in quest.objectives:
                if self._objective_done(state, objective):
                    continue
                label = objective.description or objective.target
                return (
                    f"{quest.title}——下一步是{label}。"
                    if zh
                    else f"{quest.title} - the next step is {label}."
                )
        return ""


    @staticmethod
    def _objective_done(state: GameState, objective) -> bool:
        kind, target = objective.kind, objective.target
        if kind == "obtain_item":
            return state.inventory.get(target, 0) >= objective.required_count
        if kind == "open_door":
            return bool(state.doors.get(target))
        if kind == "reach_location":
            return bool(state.flags.get(f"visited:{target}"))
        if kind == "flag":
            return bool(state.flags.get(target))
        return False


    def _improvise(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        """An action the world never defined, recorded as an attempt.

        A player may try anything: "蹲下来检查地上的裂缝" is not in any verb
        table, and refusing it teaches nothing. The rule is still a rule - the
        attempt becomes a fact everybody can see, costs a minute or two, and
        changes nothing else. Anything that *is* defined (moving, taking,
        opening, fighting) keeps its own verb and its own preconditions, so
        this can never act as a universal key.
        """
        params = params or {}
        # "attempt" is the parser's stripped copy; the raw text is only useful
        # as a fallback (a structured caller that sends "improvise" itself).
        text = str(params.get("attempt") or params.get("text") or "").strip()[:280]
        text = text.replace("[DO]", "").replace("[SAY]", "").strip()
        if not text:
            return RuleOutcome(
                ok=False,
                code="nothing_to_try",
                message="Nothing was described, so nothing was attempted.",
            )
        zh = self._is_chinese(world)
        here = next(
            (loc for loc in world.locations if loc.id == state.location_id), None
        )
        present = self._entities_present(world, state)
        effects: List[Effect] = []
        if present:
            # Doing something in a room is visible: whoever is standing there
            # notices, and that notice is a real state change (alertness), not
            # prose. Without it an attempt was indistinguishable from standing
            # still, which is why free text felt like it did nothing at all.
            for entity in present:
                effects.append(
                    Effect(kind="adjust_alert", target=entity.id, amount=1)
                )
        # The player's own words are quoted, not re-written: they are the one
        # part of the turn the engine did not author.
        quote = f"「{text}」" if zh else f"\"{text}\""
        parts = [
            f"你试着{quote}。" if zh else f"You try {quote}."
        ]
        place = here.name if here is not None else ""
        if present:
            names = "、".join(e.name for e in present)
            parts.append(
                f"{names}注意到了。" if zh else f"{names} notices."
            )
        else:
            # Nobody to react, so the world reacts instead: an attempt has to
            # turn something up. Without this the empty-room branch was a
            # longer way of saying "nothing happened" - the exact complaint
            # this change set out to fix.
            found = self._improvise_reveals(world, state, text)
            if found:
                parts.append(found)
            elif place:
                parts.append(
                    f"周围没有别人看见，{place}还是老样子。"
                    if zh
                    else f"Nobody else is here to see it; {place} stays as it was."
                )
        return RuleOutcome(
            ok=True,
            code="improvised",
            message="".join(parts),
            # An attempt is a real action: it costs time, it is perceivable by
            # everyone present, and it leaves the room's people more alert. It
            # still grants nothing the world did not already allow - no items,
            # no opened doors, no passed quests - so free text can never act as
            # a universal key.
            effects=effects,
            minutes=2,
        )

