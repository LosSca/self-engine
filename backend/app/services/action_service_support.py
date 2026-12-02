"""Shared helpers of the action pipeline.

Constants and free functions used by the mixins in the action_service_* modules.
The ActionService facade re-exports every name here, so existing imports keep
working; nothing in this module imports the facade at import time."""

from __future__ import annotations

import contextvars
import logging
from typing import Any, Dict, List, Optional
from app.utils.time import utcnow
logger = logging.getLogger(__name__)

#: True while this turn is itself the town's answer to a player turn. A
#: contextvar rather than a set: an NPC turn runs inside the player's task, so
#: a concurrent campaign in another request is unaffected.
_ATTENDANCE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "attendance_in_progress", default=False
)


def default_narrator_prompt() -> str:
    """用户写在设置里的全局写作/文风指令（没有时为空串）。

    读的是同一个 sqlite 设置表，失败不影响叙事：设置只是风格偏好，
    绝不能让一局游戏因为读设置出错而中断。
    """
    try:
        from app.db.prefs_store import get_prefs_store

        store = get_prefs_store()
        try:
            value = store.get("default_narrator_prompt", "")
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - style preferences are advisory
        return ""
    return value if isinstance(value, str) else ""


_STYLE_LABELS = {
    "concise": "用短句、信息密度高，少形容词，节奏快。",
    "balanced": "叙事自然，描写与推进各半。",
    "literary": "用文学化的长句与意象，允许细腻的环境与心理描写。",
    "gothic": "阴郁、潮湿、压抑的氛围，感官细节偏冷。",
    "wuxia": "武侠笔法：动作干脆、场面有江湖气，少解释多呈现。",
    "pulp": "通俗冒险小说节奏：悬念密集、每段都推进冲突。",
}


_PERSPECTIVE_LABELS = {
    "second": "第二人称（你），主角由玩家扮演。",
    "third": "第三人称，叙述主角的行动。",
    "first": "第一人称，以主角口吻叙述。",
}


_LENGTH_LABELS = {
    "short": "每次叙事控制在 2 段以内。",
    "medium": "每次叙事 3-5 段。",
    "long": "每次叙事可以更长，允许分场景铺陈。",
}


def _prefs() -> Dict[str, Any]:
    """一次性读出叙事相关的偏好（缺失时返回空字典）。"""
    try:
        from app.db.prefs_store import get_prefs_store

        store = get_prefs_store()
        try:
            return store.all() or {}
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - style preferences are advisory
        return {}


def narrator_style_notes(prefs: Optional[Dict[str, Any]] = None) -> List[str]:
    """把设置里的风格开关翻译成几行提示词（不改变任何规则判定）。"""
    # 晚绑定门面上的 _prefs：它仍是唯一被测试 monkeypatch 的入口。
    if prefs is None:
        from app.services import action_service as _facade

        prefs = _facade._prefs()
    values = prefs
    notes: List[str] = []
    style = values.get("narrator_style")
    if isinstance(style, str):
        style_text = style.strip()
        if style_text in _STYLE_LABELS:
            notes.append(_STYLE_LABELS[style_text])
        elif style_text:
            # 设置页允许直接写自定义风格；这里按自由文本追加，长度与 prefs 上限一致。
            notes.append(f"叙事风格要求：{style_text[:60]}")
    perspective = values.get("narrator_perspective")
    if perspective in _PERSPECTIVE_LABELS:
        notes.append(_PERSPECTIVE_LABELS[perspective])
    length = values.get("narrator_length")
    if length in _LENGTH_LABELS:
        notes.append(_LENGTH_LABELS[length])
    if values.get("narrator_show_rules"):
        notes.append("可以在叙事里简短点出判定结果（例如「察觉检定失败」），但不要输出数值表。")
    if values.get("narrator_allow_ooc"):
        notes.append("允许用 [] 包裹的场外提示与玩家交流。")
    hint = values.get("narrator_language_hint")
    if isinstance(hint, str) and hint.strip():
        notes.append(f"语气参考：{hint.strip()[:200]}")
    extra = values.get("narrator_extra_rules")
    if isinstance(extra, str) and extra.strip():
        # 用户自己写的额外要求排在最后，与内置开关冲突时以它为准。
        notes.append(f"额外要求：{extra.strip()[:800]}")
    return notes


def _now() -> str:
    return utcnow().isoformat()


#: Which authoritative fact an author-asserted call records from the world.
#: These are the same fact kinds events, quests and the rules engine speak.
FACT_KINDS = {
    "reach": "reach_location",
    "flag": "flag",
    "obtain": "item_gained",
    "open": "door_opened",
    "quest_progress": "quest_progress",
}


def _settled_event_rows(
    executions, quest_updates, version: int
) -> List[Dict[str, Any]]:
    """Domain-event rows for what one settled batch triggered.

    Shared by the turn lane and the author/debug lane so both leave the same
    audit trail in the event store.
    """
    rows: List[Dict[str, Any]] = []
    for execution in executions:
        rows.append(
            {
                "event_type": f"event.{execution.status}",
                "payload": {
                    "event_id": execution.event_id,
                    "name": execution.name,
                    "reason": execution.reason,
                    "effects": [e.model_dump(mode="json") for e in execution.effects],
                    "branch": execution.branch,
                    "parent_event_id": execution.parent_event_id,
                    "depth": execution.depth,
                },
                "state_version": version,
            }
        )
    for update in quest_updates:
        if update.error:
            quest_type = "quest.reward_failed"
        elif update.status == "completed":
            quest_type = "quest.completed"
        elif update.status == "failed":
            quest_type = "quest.failed"
        else:
            quest_type = "quest.progressed"
        payload = {"quest_id": update.quest_id, "objectives": update.objectives}
        if update.error:
            payload["error"] = update.error
        if update.rewards_applied:
            payload["rewards"] = [
                effect.model_dump(mode="json") for effect in update.rewards_applied
            ]
        rows.append(
            {
                "event_type": quest_type,
                "payload": payload,
                "state_version": version,
            }
        )
    return rows
