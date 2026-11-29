"""Generation endpoints default to web search and report its outcome.

The UI cannot warn about an empty lookup if the API only returns text, so these
tests pin the search metadata and the no-model/template paths at the HTTP edge.
"""
from __future__ import annotations


class _Router:
    async def complete(self, messages, **kwargs):
        return "联网生成的一段草稿"


def _fake_outcome(results=None, status="ok", message="已参考 1 条检索结果。"):
    from app.services.web_search import SearchOutcome

    hits = results or [
        {"title": "雾港", "url": "https://example.org", "snippet": "一座常年起雾的港口。"}
    ]
    return SearchOutcome(
        requested=True,
        status=status,
        engine="bing" if status == "ok" else "",
        query="雾港",
        count=len(hits) if status == "ok" else 0,
        message=message,
        results=hits if status == "ok" else [],
    )


def test_draft_defaults_to_search_and_returns_metadata(client, monkeypatch):
    from app.services import draft_generator as dg
    from app.services import web_search as ws

    seen = {}

    async def fake_search(query, *, enabled=True, limit=None, config=None):
        seen["query"] = query
        seen["enabled"] = enabled
        return _fake_outcome()

    async def fake_router(_router):
        return _Router()

    monkeypatch.setattr(ws, "run_search", fake_search)
    monkeypatch.setattr(dg, "_build_router", fake_router)
    r = client.post(
        "/api/scenarios/draft",
        json={"kind": "world", "topic": "雾港", "language": "zh"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "llm"
    assert body["search"]["status"] == "ok"
    assert body["search"]["count"] == 1
    # No search flag in the request means the default: on.
    assert seen["enabled"] is True
    assert seen["query"].startswith("雾港")


def test_draft_can_opt_out_of_search_for_one_call(client, monkeypatch):
    from app.services import draft_generator as dg
    from app.services import web_search as ws

    async def boom(*args, **kwargs):
        raise AssertionError("search must not run when the request disables it")

    async def fake_router(_router):
        return _Router()

    monkeypatch.setattr(ws, "run_search", boom)
    monkeypatch.setattr(dg, "_build_router", fake_router)
    r = client.post(
        "/api/scenarios/draft",
        json={"kind": "character", "topic": "北境", "search": False},
    )
    assert r.status_code == 200, r.text
    assert r.json()["search"]["status"] == "skipped"


def test_draft_without_a_model_is_labelled_as_template(client, monkeypatch):
    from app.services import draft_generator as dg
    from app.services import web_search as ws

    async def boom(*args, **kwargs):
        raise AssertionError("a template draft must not spend a search lookup")

    async def no_router(_router):
        return None

    monkeypatch.setattr(ws, "run_search", boom)
    monkeypatch.setattr(dg, "_build_router", no_router)
    r = client.post("/api/scenarios/draft", json={"kind": "character", "topic": "北境"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "template"
    assert body["fallback_reason"] == "no_model"
    assert body["text"] == dg.template_draft("character", "北境")


def test_draft_search_preview_explains_an_empty_result(client, monkeypatch):
    from app.services import web_search as ws
    from app.services.web_search import SearchOutcome

    async def empty(query, *, enabled=True, limit=None, config=None):
        return SearchOutcome(
            requested=True,
            status="empty",
            query=query,
            message="本次未检索到可用资料，已按你的原提示生成。",
        )

    monkeypatch.setattr(ws, "run_search", empty)
    r = client.post("/api/scenarios/draft/search", json={"query": "不存在的关键词"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 0
    assert body["results"] == []
    assert body["search"]["status"] == "empty"
    assert "本次未检索到可用资料" in body["search"]["message"]


def test_world_generation_defaults_to_search_and_feeds_fenced_notes(client, monkeypatch):
    from app.services import ai_generator
    from app.services import web_search as ws

    seen = {}

    class _World:
        world_id = "ai_test"
        name = "雾港"

        def model_dump(self, mode="json"):
            return {"world_id": self.world_id, "name": self.name}

    async def fake_search(query, *, enabled=True, limit=None, config=None):
        seen["enabled"] = enabled
        return _fake_outcome()

    async def fake_generate(router, prompt, scenario_id, world_id, language="中文", search_notes=""):
        seen["notes"] = search_notes
        seen["prompt"] = prompt
        return {"world": _World(), "counting": {"locations": 1, "items": 0}}

    monkeypatch.setattr(ws, "run_search", fake_search)
    monkeypatch.setattr(ai_generator, "router_for", lambda preset=None: object())
    monkeypatch.setattr(ai_generator, "generate_world", fake_generate)
    monkeypatch.setattr(ai_generator, "save_generated_world", lambda store, world: {})

    r = client.post("/api/v1/worlds/generate", json={"prompt": "雾港", "language": "中文"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "llm"
    assert body["search"]["status"] == "ok"
    assert seen["enabled"] is True
    assert ws.UNTRUSTED_OPEN in seen["notes"]
    assert "一座常年起雾的港口" in seen["notes"]
    assert body["counts"]["locations"] == 1


def test_world_generation_without_a_model_still_returns_a_configurable_error(client, monkeypatch):
    from app.services import ai_generator
    from app.services import web_search as ws

    async def boom(*args, **kwargs):
        raise AssertionError("no model means generation stops before searching")

    monkeypatch.setattr(ws, "run_search", boom)
    monkeypatch.setattr(ai_generator, "router_for", lambda preset=None: None)
    r = client.post("/api/v1/worlds/generate", json={"prompt": "雾港"})
    assert r.status_code == 503
    assert "未配置可用模型" in r.json()["detail"]


def test_scenario_author_defaults_to_search_and_reports_it(client, monkeypatch):
    from app.services import ai_generator, scenario_author
    from app.services import web_search as ws

    seen = {}

    async def fake_search(query, *, enabled=True, limit=None, config=None):
        seen["enabled"] = enabled
        return _fake_outcome()

    async def fake_author(
        router,
        prompt,
        world_id,
        scenario_id,
        language="中文",
        location_count=6,
        search_notes="",
    ):
        seen["notes"] = search_notes
        return {
            "world": None,
            "knowledge": [],
            "storyline": None,
            "warnings": ["只有一句梗概"],
        }

    monkeypatch.setattr(ws, "run_search", fake_search)
    monkeypatch.setattr(ai_generator, "router_for", lambda preset=None: object())
    monkeypatch.setattr(scenario_author, "author_scenario", fake_author)
    r = client.post(
        "/api/v1/scenarios/author",
        json={"prompt": "雾港", "save": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "llm"
    assert body["search"]["status"] == "ok"
    assert seen["enabled"] is True
    assert "一座常年起雾的港口" in seen["notes"]


def test_search_preferences_round_trip_and_drive_the_effective_config(client):
    from app.services.web_search import resolve_search_config

    saved = client.post(
        "/api/prefs",
        json={
            "search_engine": "bing",
            "search_max_results": 4,
            "search_timeout_seconds": 15,
            "search_base_url": "https://search.example.org/search",
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()["prefs"]
    assert body["search_engine"] == "bing"
    assert body["search_max_results"] == 4

    snapshot = client.get("/api/prefs").json()
    assert snapshot["search"] == {
        "engine": "bing",
        "max_results": 4,
        "timeout_seconds": 15.0,
        "base_url": "https://search.example.org/search",
    }
    config = resolve_search_config()
    assert config.engine == "bing"
    assert config.max_results == 4
    assert config.timeout_seconds == 15.0
    assert config.base_url == "https://search.example.org/search"


def test_search_preferences_reject_invalid_values(client):
    assert client.post("/api/prefs", json={"search_engine": "google"}).status_code == 400
    assert client.post("/api/prefs", json={"search_max_results": 0}).status_code == 400
    assert client.post("/api/prefs", json={"search_max_results": 11}).status_code == 400
    assert client.post("/api/prefs", json={"search_timeout_seconds": 0}).status_code == 400
    assert client.post("/api/prefs", json={"search_timeout_seconds": 61}).status_code == 400
    assert (
        client.post("/api/prefs", json={"search_base_url": "file:///etc/passwd"}).status_code
        == 400
    )
    assert client.post("/api/prefs", json={"search_base_url": "not a url"}).status_code == 400


def test_search_preferences_accept_an_empty_custom_endpoint(client):
    r = client.post("/api/prefs", json={"search_base_url": "", "search_timeout_seconds": 1})
    assert r.status_code == 200, r.text
    assert r.json()["prefs"]["search_base_url"] == ""
