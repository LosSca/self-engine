"""Merchant rules.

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


class ShopRules:
    """Merchant rules."""

    def _merchant_here(
        self, world: WorldDefinition, state: GameState, merchant_id: str = ""
    ):
        merchants = [
            entity
            for entity in self._entities_present(world, state)
            if entity.shop_items
        ]
        if merchant_id:
            return next(
                (entity for entity in merchants if entity.id == merchant_id),
                None,
            )
        return merchants[0] if merchants else None


    def _buy(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False, code="missing_target", message="buy requires an item id."
            )
        item = self._items(world).get(target_id)
        if item is None:
            return RuleOutcome(
                ok=False, code="unknown_item", message=f"There is no item '{target_id}'."
            )
        merchant_id = str((params or {}).get("merchant_id") or "")
        merchant = self._merchant_here(world, state, merchant_id)
        if merchant is None:
            return RuleOutcome(
                ok=False, code="merchant_absent",
                message=(
                    "那个商人不在。"
                    if self._is_chinese(world)
                    else "That merchant is not here."
                ),
            )
        if not game_clock.open_now(merchant, state):
            return RuleOutcome(
                ok=False, code="shop_closed",
                message=f"The {merchant.name} is closed at this hour.",
            )
        if target_id not in merchant.shop_items:
            return RuleOutcome(
                ok=False, code="not_for_sale",
                message=f"The {merchant.name} does not sell the {item.name}.",
            )
        if item.price <= 0:
            return RuleOutcome(
                ok=False, code="not_for_sale",
                message=f"The {item.name} has no price and cannot be bought.",
            )
        if state.currency < item.price:
            return RuleOutcome(
                ok=False, code="insufficient_funds",
                message=f"The {item.name} costs {item.price}; you have {state.currency}.",
            )
        return RuleOutcome(
            ok=True, code="bought",
            message=f"You buy the {item.name} for {item.price}.",
            effects=[
                Effect(kind="remove_currency", amount=item.price),
                Effect(kind="give_item", target=item.id, amount=1, keep_ground=True),
            ],
        )


    def _sell(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not target_id:
            return RuleOutcome(
                ok=False, code="missing_target", message="sell requires an item id."
            )
        item = self._items(world).get(target_id)
        if item is None:
            return RuleOutcome(
                ok=False, code="unknown_item", message=f"There is no item '{target_id}'."
            )
        if state.inventory.get(target_id, 0) <= 0:
            return RuleOutcome(
                ok=False, code="not_carried",
                message=f"You do not carry the {item.name}.",
            )
        merchant = self._merchant_here(world, state)
        if merchant is None:
            return RuleOutcome(
                ok=False, code="no_merchant",
                message="There is no merchant here to buy it.",
            )
        if item.price <= 0:
            return RuleOutcome(
                ok=False, code="no_value",
                message=f"The {item.name} has no trade value.",
            )
        offer = max(1, item.price // 2)
        return RuleOutcome(
            ok=True, code="sold",
            message=f"You sell the {item.name} for {offer}.",
            effects=[
                Effect(kind="remove_item", target=item.id, amount=1),
                Effect(kind="add_currency", amount=offer),
            ],
        )

