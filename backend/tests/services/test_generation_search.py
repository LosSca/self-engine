"""Search configuration, outcome states, and honest draft fallbacks.

These tests pin the four behaviours the authoring UI depends on: search can be
turned off, a failed lookup is reported instead of swallowed, a draft is still
produced from the author's prompt when search finds nothing, and a template
fallback says that it is a template.
"""
from __future__ import annotations

from app.services import draft_generator as dg
from app.services import web_search as ws


def test_engine_chain_honours_the_selected_engine():
    def names(config):
        return [engine[0] for engine in ws._engine_chain(config)]

    assert names(ws.SearchConfig(engine="duckduckgo")) == [
        "duckduckgo-html",
        "duckduckgo-lite",
    ]
    assert names(ws.SearchConfig(engine="bing")) == ["bing"]
    assert names(ws.SearchConfig(engine="custom", base_url="http://localhost:8888/search")) == [
        "custom"
    ]
    # A custom endpoint is the operator's choice: auto uses it alone.
    assert names(ws.SearchConfig(engine="auto", base_url="http://localhost:8888/search")) == [
        "custom"
    ]
    assert names(ws.SearchConfig(engine="auto")) == [
        "duckduckgo-html",
        "duckduckgo-lite",
        "bing",
    ]
    # Custom without an endpoint cannot silently fall back to the keyless chain.
    assert names(ws.SearchConfig(engine="custom")) == []


def test_resolve_config_prefers_saved_preferences(monkeypatch):
    monkeypatch.setattr(
        ws,
        "_prefs_values",
        lambda: {
            "search_engine": "bing",
            "search_max_results": 3,
            "search_timeout_seconds": 12,
            "search_base_url": "",
        },
    )
    config = ws.resolve_search_config()
    assert config.engine == "bing"
    assert config.max_results == 3
    assert config.timeout_seconds == 12.0


def test_resolve_config_clamps_corrupt_values(monkeypatch):
    monkeypatch.setattr(
        ws,
        "_prefs_values",
        lambda: {
            "search_engine": "not-an-engine",
            "search_max_results": "many",
            "search_timeout_seconds": 0,
            "search_base_url": "  ",
        },
    )
    config = ws.resolve_search_config()
    assert config.engine == "auto"
    assert config.max_results >= 1
    assert config.timeout_seconds >= 1.0


async def test_run_search_reports_disabled_without_touching_the_network(monkeypatch):
    async def boom(*args, **kwargs):
        raise AssertionError("disabled search must not call an engine")

    monkeypatch.setattr(ws, "_run_engine_chain", boom)
    outcome = await ws.run_search("北境", enabled=False)
    assert outcome.status == "skipped"
    assert outcome.requested is False
    assert "关闭联网" in outcome.message


async def test_run_search_reports_empty_after_an_engine_answered(monkeypatch):
    async def no_hits(query, cap, config):
        return [], "", [], True

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(ws, "_run_engine_chain", no_hits)
    monkeypatch.setattr(ws.asyncio, "sleep", no_sleep)
    outcome = await ws.run_search("no-such-topic", config=ws.SearchConfig(engine="bing"))
    assert outcome.status == "empty"
    assert "本次未检索到可用资料" in outcome.message
    assert outcome.count == 0


async def test_run_search_reports_error_when_nothing_answered(monkeypatch):
    async def dead(query, cap, config):
        return [], "", ["bing: ConnectError"], False

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(ws, "_run_engine_chain", dead)
    monkeypatch.setattr(ws.asyncio, "sleep", no_sleep)
    outcome = await ws.run_search("北境", config=ws.SearchConfig(engine="bing"))
    assert outcome.status == "error"
    assert "联网检索失败" in outcome.message
    assert "ConnectError" in outcome.error


async def test_run_search_returns_hits_and_engine(monkeypatch):
    async def hit(query, cap, config):
        return (
            [{"title": "Beowulf", "url": "https://example.org", "snippet": "epic"}],
            "bing",
            [],
            True,
        )

    monkeypatch.setattr(ws, "_run_engine_chain", hit)
    outcome = await ws.run_search("Beowulf", config=ws.SearchConfig(engine="bing"))
    assert outcome.status == "ok"
    assert outcome.engine == "bing"
    assert outcome.count == 1
    assert outcome.results[0]["title"] == "Beowulf"


async def test_custom_engine_without_an_endpoint_is_a_configuration_error():
    outcome = await ws.run_search("北境", config=ws.SearchConfig(engine="custom"))
    assert outcome.status == "error"
    assert "自定义搜索端点" in outcome.message


class _RecordingRouter:
    def __init__(self, reply="drafted"):
        self.messages = None
        self.reply = reply

    async def complete(self, messages, **kwargs):
        self.messages = messages
        return self.reply


async def test_no_model_returns_a_labelled_template_without_searching(monkeypatch):
    async def boom(*args, **kwargs):
        raise AssertionError("no model means there is nothing to ground")

    async def none_router(_router):
        return None

    monkeypatch.setattr(dg, "_build_router", none_router)
    monkeypatch.setattr("app.services.web_search.run_search", boom)
    outcome = await dg.generate_draft_outcome("character", topic="贝奥武夫", search=True)
    assert outcome.provider == "template"
    assert outcome.fallback_reason == "no_model"
    assert outcome.text == dg.template_draft("character", "贝奥武夫")
    assert outcome.search["status"] == "skipped"


async def test_empty_search_still_generates_from_the_original_prompt(monkeypatch):
    from app.services.web_search import SearchOutcome

    async def empty_search(query, *, enabled=True, limit=None, config=None):
        return SearchOutcome(
            requested=True,
            status="empty",
            query=query,
            message="本次未检索到可用资料，已按你的原提示生成。可以补充更具体的关键词后重试。",
        )

    router = _RecordingRouter("他来自北境。")

    async def fake_router(_router):
        return router

    monkeypatch.setattr("app.services.web_search.run_search", empty_search)
    monkeypatch.setattr(dg, "_build_router", fake_router)
    outcome = await dg.generate_draft_outcome("character", topic="北境", search=True)
    assert outcome.provider == "llm"
    assert outcome.text == "他来自北境。"
    assert outcome.search["status"] == "empty"
    prompt = router.messages[-1]["content"]
    assert "SEARCH STATUS" in prompt
    assert "北境" in prompt


async def test_search_failure_keeps_the_draft_and_reports_the_error(monkeypatch):
    from app.services.web_search import SearchOutcome

    router = _RecordingRouter("still drafted")

    async def failed_search(query, *, enabled=True, limit=None, config=None):
        return SearchOutcome(
            requested=True,
            status="error",
            query=query,
            message="联网检索失败，已按你的原提示生成。",
            error="bing: ConnectError",
        )

    async def fake_router(_router):
        return router

    monkeypatch.setattr("app.services.web_search.run_search", failed_search)
    monkeypatch.setattr(dg, "_build_router", fake_router)
    outcome = await dg.generate_draft_outcome("world", topic="雾港", search=True)
    assert outcome.provider == "llm"
    assert outcome.text == "still drafted"
    assert outcome.search["status"] == "error"
    # The model is told not to pretend it searched; the author's prompt survives.
    assert "SEARCH STATUS" in router.messages[-1]["content"]
    assert "雾港" in router.messages[-1]["content"]


async def test_disabled_search_leaves_the_prompt_ungrounded(monkeypatch):
    router = _RecordingRouter("plain")

    async def boom(*args, **kwargs):
        raise AssertionError("search was disabled for this operation")

    async def fake_router(_router):
        return router

    monkeypatch.setattr("app.services.web_search.run_search", boom)
    monkeypatch.setattr(dg, "_build_router", fake_router)
    outcome = await dg.generate_draft_outcome("character", topic="北境", search=False)
    assert outcome.search["status"] == "skipped"
    assert "WEB NOTES" not in router.messages[-1]["content"]
    assert "SEARCH STATUS" not in router.messages[-1]["content"]
