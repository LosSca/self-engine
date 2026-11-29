"""Deeper coverage of the model-written option layer.

The review found suggestions_model.py had only happy-path tests: the author
switches (no talking, no investigating), the story hint, option-count clamping,
intent-based de-duplication and the timeout fallback were untested.  These are
the paths a player hits after changing the option panel, so they get pinned
here.
"""
import asyncio
import json

from app.services.suggestions import allowed_targets
from app.services.suggestions_model import (
    check_option,
    guidance_prompt,
    merge_options,
    model_suggestions,
    parse_options,
)


def _guidance(**overrides):
    base = {
        "location": "驾驶舱",
        "exits": ["货舱", "休息室"],
        "doors": ["气闸门"],
        "keys": [],
        "here_items": ["手电筒"],
        "characters": ["工程师艾拉"],
        "hostiles": [],
        "held": [],
        "quest": [],
        "in_combat": False,
        "language": "zh",
    }
    base.update(overrides)
    return base


def _rules():
    return [
        {"action": "观察四周", "speech": "", "target": ""},
        {"action": "检查驾驶舱", "speech": "", "target": ""},
        {"action": "等待", "speech": "", "target": ""},
    ]


class _StubRouter:
    def __init__(self, reply=None, error=None, delay=0.0):
        self.reply = reply
        self.error = error
        self.delay = delay
        self.calls = []

    async def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.reply


def test_object_reply_with_options_or_suggestions_key_is_accepted():
    targets = allowed_targets(_guidance())
    for key in ("options", "suggestions"):
        reply = json.dumps({key: [{"action": "走向货舱"}]}, ensure_ascii=False)
        assert [item["action"] for item in parse_options(reply, targets)] == ["走向货舱"]


def test_author_switches_remove_talk_and_investigate_options():
    targets = allowed_targets(_guidance())
    talk = {"speech": "主引擎怎么了？", "target": "工程师艾拉"}
    look = {"action": "检查手电筒"}

    assert check_option(talk, targets, allow_speech=False) is None
    assert check_option(look, targets, allow_investigate=False) is None
    assert check_option(talk, targets) is not None
    assert check_option(look, targets) is not None


def test_guidance_prompt_clamps_count_and_follows_the_switches():
    tight = guidance_prompt(_guidance(), count=99)
    assert "恰好 5 条" in tight
    assert "恰好 2 条" in guidance_prompt(_guidance(), count=1)

    no_talk = guidance_prompt(_guidance(), allow_speech=False)
    assert "不要生成「说话」类选项" in no_talk
    assert "把台词原文放进 speech" not in no_talk

    no_look = guidance_prompt(_guidance(), allow_investigate=False)
    assert "不要生成「检查／调查」类选项" in no_look


def test_guidance_prompt_includes_the_story_hint_and_extra_rules():
    story = _guidance(
        story={"chapter": "走廊", "next": "医疗舱", "goal": ["医疗舱"]}
    )
    prompt = guidance_prompt(story, extra_rules="不要出现英文", use_story=True)
    assert "故事进度" in prompt
    assert "下一章《医疗舱》" in prompt
    assert "前往医疗舱" in prompt
    assert "不要出现英文" in prompt

    without = guidance_prompt(story, use_story=False)
    assert "故事进度" not in without

    long_rule = "规" * 700
    clipped = guidance_prompt(_guidance(), extra_rules=long_rule)
    assert "规" * 600 in clipped
    assert "规" * 601 not in clipped


def test_merge_dedupes_by_intent_not_phrasing():
    merged = merge_options(
        [
            {"action": "走向货舱", "speech": "", "target": ""},
            {"action": "前往货舱", "speech": "", "target": ""},
        ],
        _rules(),
        allowed_targets(_guidance()),
    )
    fronts = [item["action"] for item in merged]
    assert fronts == ["走向货舱", "观察四周", "检查驾驶舱"]


def test_merge_strips_a_chip_the_action_already_names():
    merged = merge_options(
        [{"action": "走向货舱", "speech": "", "target": "货舱", "target_id": "exit-1"}],
        _rules(),
        allowed_targets(_guidance()),
    )
    assert merged[0] == {"action": "走向货舱", "speech": "", "target": ""}


def test_model_suggestions_passes_panel_settings_to_the_prompt():
    router = _StubRouter(reply=json.dumps([{"action": "走向货舱"}], ensure_ascii=False))
    asyncio.run(
        model_suggestions(
            router,
            _guidance(),
            fallback=_rules(),
            count=4,
            extra_rules="只用中文",
            allow_speech=False,
            allow_investigate=False,
        )
    )
    prompt = router.calls[0][0][1]["content"]
    assert "恰好 4 条" in prompt
    assert "只用中文" in prompt
    assert "不要生成「说话」类选项" in prompt
    assert "不要生成「检查／调查」类选项" in prompt


def test_model_suggestions_records_how_many_options_the_model_wrote():
    router = _StubRouter(reply=json.dumps([{"action": "走向货舱"}], ensure_ascii=False))
    stats = {}
    asyncio.run(model_suggestions(router, _guidance(), fallback=_rules(), stats=stats))
    assert stats["model_options"] == 1


def test_model_suggestions_times_out_to_the_rule_options():
    router = _StubRouter(reply="[]", delay=0.05)
    options = asyncio.run(
        model_suggestions(router, _guidance(), fallback=_rules(), timeout=0.001)
    )
    assert [item["action"] for item in options] == ["观察四周", "检查驾驶舱", "等待"]
