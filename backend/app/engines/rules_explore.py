"""Exploration rules.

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
from app.engines.rules_support import _line, _end


class ExploreRules:
    """Exploration rules."""

    def _look(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if target_id:
            return RuleOutcome(
                ok=False,
                code="unsupported_target",
                message="look describes the current location; inspecting a target is not supported.",
            )
        locations = self._locations(world)
        items = self._items(world)
        doors = self._doors(world)
        loc = locations.get(state.location_id)
        if loc is None:
            return RuleOutcome(
                ok=False,
                code="unknown_location",
                message=f"The current location '{state.location_id}' is not defined.",
            )
        here = [
            items[item_id].name
            for item_id in loc.item_ids
            if item_id in items and state.item_locations.get(item_id) == loc.id
        ]
        door_names = [
            f"{doors[door_id].name} ({'open' if self._door_is_open(state, doors[door_id]) else 'closed'})"
            for door_id in loc.door_ids
            if door_id in doors
        ]
        exits = [
            locations[exit_def.target_id].name
            for exit_def in loc.exits
            if exit_def.target_id in locations
        ]
        people = [entity.name for entity in self._entities_present(world, state)]
        containers = []
        for entity in world.entities:
            if entity.kind != "object":
                continue
            if entity_location(state, world, entity.id) != state.location_id:
                continue
            contents = [
                items[item_id].name
                for item_id in entity.items
                if item_id in items
                and entity_item_count(state, world, entity.id, item_id) > 0
            ]
            if contents:
                containers.append(f"{entity.name}: " + ", ".join(contents))
        zh = self._is_chinese(world)
        parts = [loc.description or loc.name]
        if here:
            parts.append(_line(zh, "可看见：", "You can see: ") + ", ".join(here) + _end(zh))
        if door_names:
            parts.append(_line(zh, "门：", "Doors: ") + ", ".join(door_names) + _end(zh))
        if people:
            parts.append(_line(zh, "这里有：", "People here: ") + ", ".join(people) + _end(zh))
        if containers:
            parts.append(_line(zh, "容器：", "Containers here: ") + "; ".join(containers) + _end(zh))
        if exits:
            parts.append(_line(zh, "出口：", "Exits: ") + ", ".join(exits) + _end(zh))
        return RuleOutcome(
            ok=True,
            code="looked",
            message=" ".join(parts),
        )


    def _investigate(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return self._look(world, state, None, params)
        locations = self._locations(world)
        items = self._items(world)
        doors = self._doors(world)
        entities = {entity.id: entity for entity in world.entities}

        entity = entities.get(target_id)
        if entity is not None:
            if entity_location(state, world, entity.id) != state.location_id:
                return RuleOutcome(
                    ok=False, code="entity_not_here",
                    message=self._someone_not_here(entity, world, state),
                )
            parts = [f"{entity.name}: {entity.description or entity.kind}."]
            record = state.entities.get(entity.id)
            if record is not None and entity.kind != "object":
                parts.append(f"HP {record.hp}/{record.max_hp}.")
            contents = [
                items[item_id].name
                for item_id in entity.items
                if item_id in items
                and entity_item_count(state, world, entity.id, item_id) > 0
            ]
            if contents:
                parts.append("It holds: " + ", ".join(contents) + ".")
            if entity.dialogue and entity.kind != "object":
                parts.append("It seems willing to talk.")
            return RuleOutcome(ok=True, code="investigated", message=" ".join(parts))

        item = items.get(target_id)
        if item is not None:
            held = state.inventory.get(target_id, 0) > 0
            on_ground = state.item_locations.get(target_id) == state.location_id
            in_container = any(
                entity_location(state, world, candidate.id) == state.location_id
                and entity_item_count(state, world, candidate.id, target_id) > 0
                for candidate in world.entities
            )
            if not (held or on_ground or in_container):
                return RuleOutcome(
                    ok=False, code="item_not_here",
                    message=(
                        f"{item.name}不在这里。"
                        if self._is_chinese(world)
                        else f"The {item.name} is not here."
                    ),
                )
            where = (
                "you carry it" if held
                else "it is on the ground" if on_ground
                else "it is inside something here"
            )
            return RuleOutcome(
                ok=True, code="investigated",
                message=f"{item.name}: {item.description or 'no notable detail'} ({where}).",
            )

        door = doors.get(target_id)
        if door is not None:
            if door.location_id != state.location_id:
                return RuleOutcome(
                    ok=False, code="door_not_here",
                    message=(
                        f"{door.name}不在这里。"
                        if self._is_chinese(world)
                        else f"The {door.name} is not here."
                    ),
                )
            is_open = self._door_is_open(state, door)
            detail = "open" if is_open else ("locked" if door.locked else "closed")
            key = ""
            if door.key_item_id and door.key_item_id in items:
                key = f" It needs the {items[door.key_item_id].name}."
            return RuleOutcome(
                ok=True, code="investigated",
                message=f"{door.name}: {detail}.{key}",
            )

        location = locations.get(target_id)
        if location is not None:
            if target_id != state.location_id and not any(
                exit_def.target_id == target_id
                for exit_def in (locations.get(state.location_id).exits if state.location_id in locations else [])
            ):
                return RuleOutcome(
                    ok=False, code="location_not_here",
                    message=f"{location.name} is not within view.",
                )
            return RuleOutcome(
                ok=True, code="investigated",
                message=f"{location.name}: {location.description or 'no description'}",
            )

        return RuleOutcome(
            ok=False, code="unknown_target",
            message=f"There is nothing called '{target_id}' to investigate.",
        )


    def _exit_problem(
        self,
        world: WorldDefinition,
        state: GameState,
        locations: Dict[str, LocationDef],
        doors: Dict[str, DoorDef],
        items: Dict[str, ItemDef],
        source_id: str,
        destination_id: str,
    ) -> Optional[RuleOutcome]:
        source = locations.get(source_id)
        destination = locations.get(destination_id)
        if source is None or destination is None:
            return RuleOutcome(
                ok=False, code="unknown_location",
                message="The route names an undefined location.",
            )
        exit_def = next(
            (e for e in source.exits if e.target_id == destination_id), None
        )
        if exit_def is None:
            return RuleOutcome(
                ok=False, code="no_route",
                message=(
                    f"从{source.name}没法直接到{destination.name}。"
                    if self._is_chinese(world)
                    else f"You cannot reach {destination.name} from {source.name}."
                ),
            )
        if exit_def.requires_item_id:
            if state.inventory.get(exit_def.requires_item_id, 0) <= 0:
                item = items.get(exit_def.requires_item_id)
                name = item.name if item else exit_def.requires_item_id
                return RuleOutcome(
                    ok=False, code="missing_item",
                    message=(
                        f"去那边需要{name}。"
                        if self._is_chinese(world)
                        else f"You need the {name} to go that way."
                    ),
                )
        if exit_def.door_id:
            door = doors.get(exit_def.door_id)
            if door is None:
                return RuleOutcome(
                    ok=False, code="unknown_door",
                    message=f"The way is blocked by an undefined door '{exit_def.door_id}'.",
                )
            if not self._door_is_open(state, door):
                # "It is closed, find a way" leaves the player with nothing to
                # act on. The door knows its key, and the key is usually
                # visible in this very room - that is the next move.
                return RuleOutcome(
                    ok=False, code="exit_blocked",
                    message=self._blocked_door_message(world, state, door),
                )
        return None


    def _blocked_door_message(
        self, world: WorldDefinition, state: GameState, door
    ) -> str:
        """Why the way is shut, and what would open it."""
        zh = self._is_chinese(world)
        key_id = getattr(door, "key_item_id", None)
        key = next((i for i in world.items if i.id == key_id), None)
        if key is None:
            return (
                f"{door.name}关着，先想办法打开它。"
                if zh
                else f"The {door.name} is closed."
            )
        carried = state.inventory.get(key.id, 0) > 0
        here = state.item_locations.get(key.id) == state.location_id
        if carried:
            return (
                f"{door.name}锁着。你身上有{key.name}，试试用它。"
                if zh
                else f"The {door.name} is locked. You are carrying the {key.name} - try using it."
            )
        if here:
            return (
                f"{door.name}锁着，需要{key.name}。它就在这儿。"
                if zh
                else f"The {door.name} is locked; it needs the {key.name}, which is right here."
            )
        return (
            f"{door.name}锁着，需要{key.name}。"
            if zh
            else f"The {door.name} is locked; it needs the {key.name}."
        )


    def _move(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if state.combat.get("active") or state.flags.get("combat_active"):
            return RuleOutcome(
                ok=False,
                code="combat_active",
                message="You cannot move during combat; use flee to escape first.",
            )
        if not target_id:
            return RuleOutcome(
                ok=False,
                code="missing_target",
                message="move requires a target_id (the destination location id).",
            )
        locations = self._locations(world)
        doors = self._doors(world)
        items = self._items(world)
        if state.location_id not in locations:
            return RuleOutcome(
                ok=False,
                code="unknown_location",
                message=f"The current location '{state.location_id}' is not defined.",
            )
        destination = locations.get(target_id)
        if destination is None:
            return RuleOutcome(
                ok=False,
                code="unknown_location",
                message=f"The destination '{target_id}' is not defined.",
            )
        if target_id == state.location_id:
            # The player named the room they are already in. That is not a
            # failed move, it is a correct answer about where they are: the
            # world did hear them, it just has nothing to do.
            return RuleOutcome(
                ok=True,
                code="already_here",
                message=(
                    f"你已经在{destination.name}了。"
                    if self._is_chinese(world)
                    else f"You are already in {destination.name}."
                ),
                effects=[],
            )

        path, problem = self._path_problem(
            world, state, locations, doors, items, target_id, params
        )
        if problem is not None:
            return problem

        if len(path) > 1:
            message = f"You travel to {destination.name}."
        else:
            message = f"You move to {destination.name}."
        return RuleOutcome(
            ok=True,
            code="moved",
            message=message,
            effects=[Effect(kind="move_player", target=target_id)],
        )


    def _path_problem(
        self,
        world: WorldDefinition,
        state: GameState,
        locations: Dict[str, LocationDef],
        doors: Dict[str, DoorDef],
        items: Dict[str, ItemDef],
        target_id: str,
        params: Optional[Dict[str, Any]],
    ) -> Tuple[List[str], Optional[RuleOutcome]]:
        """The validated route to a destination, or why it cannot be walked.

        Shared by `move` (the player) and `travel` (an actor that was already
        routed elsewhere), so both answer exactly the same question with exactly
        the same rules - one route validator, not two.
        """
        raw_path = (params or {}).get("path")
        path: List[str] = []
        if isinstance(raw_path, list) and raw_path:
            if not all(isinstance(step, str) and step for step in raw_path):
                return [], RuleOutcome(
                    ok=False, code="invalid_path",
                    message="path must be a non-empty list of location ids.",
                )
            if raw_path[-1] != target_id:
                return [], RuleOutcome(
                    ok=False, code="invalid_path",
                    message="the path must end at the destination.",
                )
            if len(raw_path) > len(locations):
                return [], RuleOutcome(
                    ok=False, code="invalid_path",
                    message="the path is longer than the world has locations.",
                )
            path = list(raw_path)
        else:
            path = [target_id]

        cursor = state.location_id
        for step in path:
            problem = self._exit_problem(
                world, state, locations, doors, items, cursor, step
            )
            if problem is not None:
                return [], problem
            cursor = step
        return path, None


    def _travel(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        """Route an already-chosen destination for a non-player actor.

        Identical rules, identical exit checks as `move`; only the resulting
        effect differs, because an NPC walking has to change *its* position
        rather than the player's. This is not a second movement system: it is
        the same validator with a different effect at the end.
        """
        if not target_id:
            return RuleOutcome(
                ok=False,
                code="missing_target",
                message="travel requires a target_id (the destination location id).",
            )
        locations = self._locations(world)
        if target_id not in locations:
            return RuleOutcome(
                ok=False,
                code="unknown_location",
                message=f"The destination '{target_id}' is not defined.",
            )
        actor_id = str((params or {}).get("actor_id") or "")
        path, problem = self._path_problem(
            world, state, locations, self._doors(world), self._items(world), target_id, params
        )
        if problem is not None:
            return problem
        destination = locations[target_id]
        return RuleOutcome(
            ok=True,
            code="traveled",
            message=f"{destination.name} reached in {len(path)} step(s).",
            effects=[Effect(kind="entity_travel", target=actor_id, value=target_id)],
        )

