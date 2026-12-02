"""Item, door and crafting rules.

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


class ItemRules:
    """Item, door and crafting rules."""

    def _equip(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False, code="missing_target", message="equip requires an item id."
            )
        item = self._items(world).get(target_id)
        if item is None:
            return RuleOutcome(
                ok=False, code="unknown_item", message=f"There is no item '{target_id}'."
            )
        if not item.slot:
            return RuleOutcome(
                ok=False, code="not_equippable",
                message=f"The {item.name} cannot be equipped.",
            )
        if state.inventory.get(target_id, 0) <= 0:
            return RuleOutcome(
                ok=False, code="not_carried",
                message=f"You do not carry the {item.name}.",
            )
        return RuleOutcome(
            ok=True, code="equipped",
            message=f"You equip the {item.name}.",
            effects=[Effect(kind="equip_item", target=target_id)],
        )


    def _unequip(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        items = self._items(world)
        slot = target_id if target_id in state.equipment else ""
        if not slot and target_id:
            slot = next(
                (name for name, item_id in state.equipment.items() if item_id == target_id),
                "",
            )
        if not slot and not target_id and len(state.equipment) == 1:
            slot = next(iter(state.equipment))
        if not slot:
            return RuleOutcome(
                ok=False, code="not_equipped",
                message="That item is not equipped.",
            )
        item_id = state.equipment.get(slot, "")
        name = items[item_id].name if item_id in items else item_id
        return RuleOutcome(
            ok=True, code="unequipped",
            message=f"You remove the {name}.",
            effects=[Effect(kind="unequip_item", target=slot)],
        )


    def _give_item(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        """Move one item between the player and an actor standing here.

        Both directions live in one verb because they are one rule: an item
        changes hands. An amount is honoured so a produce exchange can move two
        ores at a time, but it can never move more than the giver has.
        """
        params = params or {}
        to_id = str(params.get("to_id") or "").strip()
        from_id = str(params.get("from_id") or "").strip()
        item = self._items(world).get(target_id or "")
        if item is None:
            return RuleOutcome(
                ok=False,
                code="unknown_item",
                message=f"There is no item '{target_id}' to give.",
            )
        actor = str(to_id or from_id)
        entity = next((entry for entry in world.entities if entry.id == actor), None)
        if entity is None:
            return RuleOutcome(
                ok=False,
                code="unknown_recipient",
                message="Nobody here can take that item.",
            )
        if entity_location(state, world, entity.id) != state.location_id:
            return RuleOutcome(
                ok=False,
                code="not_here",
                message=self._someone_not_here(entity, world, state),
            )
        try:
            amount = max(1, int(params.get("amount", 1)))
        except (TypeError, ValueError):
            return RuleOutcome(
                ok=False,
                code="invalid_amount",
                message="An amount has to be a whole number of items.",
            )
        if to_id:
            if state.inventory.get(item.id, 0) < amount:
                return RuleOutcome(
                    ok=False,
                    code="not_carried",
                    message=f"You do not carry {amount} {item.name}.",
                )
            effects = [
                # The first effect consumes the player's copy, the second puts
                # one in the recipient's hands: give_entity is the registered
                # transfer, not a second inventory mechanism.
                Effect(kind="remove_item", target=item.id, amount=amount),
                Effect(
                    kind="give_entity",
                    target=entity.id,
                    value=item.id,
                    amount=amount,
                ),
            ]
            code, verb = "given", "gave"
        else:
            if entity_item_count(state, world, entity.id, item.id) < amount:
                return RuleOutcome(
                    ok=False,
                    code="not_holding",
                    message=f"{entity.name} has no {item.name} to take.",
                )
            effects = [
                Effect(
                    kind="take_entity",
                    target=entity.id,
                    value=item.id,
                    amount=amount,
                ),
            ]
            code, verb = "received", "took"
        return RuleOutcome(
            ok=True,
            code=code,
            message=f"You {verb} {amount} {item.name}.",
            effects=effects,
            minutes=1,
        )


    def _take(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False,
                code="missing_target",
                message="take requires a target_id (the item id).",
            )
        items = self._items(world)
        item = items.get(target_id)
        if item is None:
            return RuleOutcome(
                ok=False,
                code="unknown_item",
                message=f"There is no item '{target_id}' in this world.",
            )
        owner_id: Optional[str] = None
        for entity in world.entities:
            if entity_location(state, world, entity.id) != state.location_id:
                continue
            if entity_item_count(state, world, entity.id, target_id) > 0:
                owner_id = entity.id
                break
        loose_here = state.item_locations.get(target_id) == state.location_id
        if not loose_here and owner_id is None:
            return RuleOutcome(
                ok=False,
                code="item_not_here",
                message=(
                    f"{item.name}不在这里。"
                    if self._is_chinese(world)
                    else f"The {item.name} is not here."
                ),
            )
        # "Already carrying one" is not a reason to refuse: a stack of ore is a
        # stack, and the verb has to be able to pick up a second piece or
        # nothing made of two pieces could ever be assembled. Refusing is only
        # right when there is no *source* for another copy - otherwise the rule
        # would happily mint a copy out of a thing you already hold.
        if state.inventory.get(target_id, 0) > 0 and not (
            loose_here or owner_id is not None
        ):
            return RuleOutcome(
                ok=False,
                code="already_carried",
                message=(
                    f"你身上已经有{item.name}了。"
                    if self._is_chinese(world)
                    else f"You are already carrying the {item.name}."
                ),
            )
        if item.pickup_requires:
            unmet = [
                condition
                for condition in item.pickup_requires
                if not condition_holds(state, world, condition)
            ]
            if unmet:
                reasons = "; ".join(
                    self._describe_condition(condition) for condition in unmet
                )
                return RuleOutcome(
                    ok=False,
                    code="pickup_refused",
                    message=f"You cannot pick up the {item.name} yet: {reasons}.",
                )
        if owner_id is not None:
            return RuleOutcome(
                ok=True,
                code="taken",
                message=f"You take the {item.name}.",
                effects=[
                    Effect(
                        kind="take_entity",
                        target=owner_id,
                        value=target_id,
                        amount=1,
                    )
                ],
            )
        return RuleOutcome(
            ok=True,
            code="taken",
            message=f"You pick up the {item.name}.",
            effects=[Effect(kind="give_item", target=target_id, amount=1)],
        )


    def _open(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False,
                code="missing_target",
                message="open requires a target_id (the door id).",
            )
        doors = self._doors(world)
        items = self._items(world)
        door = doors.get(target_id)
        if door is None:
            return RuleOutcome(
                ok=False,
                code="unknown_door",
                message=f"There is no door '{target_id}' here.",
            )
        if door.location_id != state.location_id:
            return RuleOutcome(
                ok=False,
                code="door_not_here",
                message=(
                    f"{door.name}不在这里。"
                    if self._is_chinese(world)
                    else f"The {door.name} is not here."
                ),
            )
        if self._door_is_open(state, door):
            return RuleOutcome(
                ok=False,
                code="door_already_open",
                message=f"The {door.name} is already open.",
            )
        if door.locked:
            key_id = door.key_item_id
            if not key_id:
                return RuleOutcome(
                    ok=False,
                    code="door_locked",
                    message=f"The {door.name} is locked and no key is configured for it.",
                )
            key = items.get(key_id)
            key_name = key.name if key else key_id
            if state.inventory.get(key_id, 0) <= 0:
                return RuleOutcome(
                    ok=False,
                    code="door_locked",
                    message=(
                        f"{door.name}锁着，需要{key_name}。"
                        if self._is_chinese(world)
                        else f"The {door.name} is locked. You need the {key_name}."
                    ),
                )
            effects: List[Effect] = [Effect(kind="open_door", target=door.id)]
            if door.consumes_key:
                effects.append(Effect(kind="remove_item", target=key_id, amount=1))
            return RuleOutcome(
                ok=True,
                code="door_unlocked",
                message=f"You unlock the {door.name} with the {key_name} and pull it open.",
                effects=effects,
            )
        return RuleOutcome(
            ok=True,
            code="door_opened",
            message=f"You open the {door.name}.",
            effects=[Effect(kind="open_door", target=door.id)],
        )


    def _use(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False,
                code="missing_target",
                message="use requires a target_id (the item id).",
            )
        items = self._items(world)
        doors = self._doors(world)
        item = items.get(target_id)
        if item is None:
            return RuleOutcome(
                ok=False,
                code="unknown_item",
                message=f"There is no item '{target_id}' in this world.",
            )
        if state.inventory.get(target_id, 0) <= 0:
            return RuleOutcome(
                ok=False,
                code="item_not_carried",
                message=f"You are not carrying the {item.name}.",
            )
        # Authored behaviour wins: the world decides what using this item does.
        if item.use_effects:
            effects: List[Effect] = list(item.use_effects)
            if item.consumable:
                effects.append(Effect(kind="remove_item", target=target_id, amount=1))
            return RuleOutcome(
                ok=True,
                code="used_item",
                message=f"You use the {item.name}.",
                effects=effects,
            )
        # Otherwise the built-in behaviour: a key standing at its own door.
        usable_doors = [
            door
            for door in world.doors
            if door.key_item_id == target_id
            and door.location_id == state.location_id
            and not self._door_is_open(state, door)
        ]
        if not usable_doors:
            return RuleOutcome(
                ok=False,
                code="nothing_happens",
                message=f"You use the {item.name}, but nothing happens.",
            )
        door = usable_doors[0]
        door_effects: List[Effect] = [Effect(kind="open_door", target=door.id)]
        if door.consumes_key:
            door_effects.append(
                Effect(kind="remove_item", target=target_id, amount=1)
            )
        return RuleOutcome(
            ok=True,
            code="used_item",
            message=f"You use the {item.name} to open the {door.name}.",
            effects=door_effects,
        )



    def _dismantle(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False,
                code="missing_target",
                message="dismantle requires a target_id (the item id).",
            )
        items = self._items(world)
        item = items.get(target_id)
        if item is None:
            return RuleOutcome(
                ok=False,
                code="unknown_item",
                message=f"There is no item '{target_id}' in this world.",
            )
        if state.inventory.get(target_id, 0) <= 0:
            return RuleOutcome(
                ok=False,
                code="item_not_carried",
                message=f"You are not carrying the {item.name}.",
            )
        # An affordance is permission to try: the world says what this breaks
        # into, and says nothing (or nothing usable) when it cannot be broken.
        parts = [part for part in item.dismantles_to if part]
        if not parts:
            return RuleOutcome(
                ok=False,
                code="cannot_dismantle",
                message=f"The {item.name} cannot be taken apart.",
            )
        unknown = [part for part in parts if part not in items]
        if unknown:
            return RuleOutcome(
                ok=False,
                code="unknown_part",
                message=(
                    f"The {item.name} is defined to contain {', '.join(unknown)}, "
                    "which this world does not define."
                ),
            )
        effects: List[Effect] = [Effect(kind="remove_item", target=target_id, amount=1)]
        effects.extend(Effect(kind="give_item", target=part, amount=1) for part in parts)
        names = ", ".join(items[part].name for part in parts)
        return RuleOutcome(
            ok=True,
            code="dismantled",
            message=f"You take the {item.name} apart and keep: {names}.",
            effects=effects,
        )


    def _combine(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False,
                code="missing_target",
                message="combine requires a target_id (the item to build).",
            )
        items = self._items(world)
        product = items.get(target_id)
        if product is None:
            return RuleOutcome(
                ok=False,
                code="unknown_item",
                message=f"There is no item '{target_id}' in this world.",
            )
        # params.parts lets a caller try an authored recipe variant; otherwise
        # the item's own made_from list is the only recipe there is.
        requested = params.get("parts") if isinstance(params, dict) else None
        parts = [str(part) for part in requested] if isinstance(requested, list) else []
        if not parts:
            parts = [part for part in product.made_from if part]
        if not product.craftable or not parts:
            return RuleOutcome(
                ok=False,
                code="not_craftable",
                message=f"The {product.name} cannot be built.",
            )
        unknown = [part for part in parts if part not in items]
        if unknown:
            return RuleOutcome(
                ok=False,
                code="unknown_part",
                message=(
                    f"Building the {product.name} needs {', '.join(unknown)}, "
                    "which this world does not define."
                ),
            )
        missing = [
            part
            for part in dict.fromkeys(parts)
            if state.inventory.get(part, 0) < parts.count(part)
        ]
        if missing:
            names = ", ".join(items[part].name for part in missing)
            return RuleOutcome(
                ok=False,
                code="missing_parts",
                message=f"You still need: {names}.",
            )
        effects: List[Effect] = [
            Effect(kind="remove_item", target=part, amount=parts.count(part))
            for part in dict.fromkeys(parts)
        ]
        effects.append(Effect(kind="give_item", target=target_id, amount=1))
        return RuleOutcome(
            ok=True,
            code="combined",
            message=f"You put the parts together and make a {product.name}.",
            effects=effects,
        )


    def _wait(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        """Time passes and nothing else happens.

        Movement of the clock is not this rule's job: the action catalogue
        declares how many minutes a verb costs and the commit applies it. This
        rule only answers "may the player do nothing here", which is always yes,
        and names the new time in its message so the narration can use it.
        """
        params = params or {}
        minutes = params.get("minutes")
        if minutes is None:
            spec = get_action("wait")
            minutes = spec.minutes if spec and spec.minutes is not None else 60
        try:
            minutes = max(1, int(minutes))
        except (TypeError, ValueError):
            return RuleOutcome(
                ok=False,
                code="invalid_duration",
                message="Waiting needs a whole number of minutes.",
            )
        return RuleOutcome(
            ok=True,
            code="waited",
            message=(
                f"你等了大约{minutes}分钟。"
                if self._is_chinese(world)
                else f"You wait for about {minutes} minutes."
            ),
            # The only verb whose length the player chooses: without this the
            # clock would follow the catalogue's nominal minute and a request
            # for "a night" would advance by one.
            minutes=minutes,
        )

    # -- combat -------------------------------------------------------------

