"""Model options must survive the same rules predicate the click will run."""
from app.api import routes_engine_actions as rea
from app.services.world_service import build_initial_state
from tests.support import village_world


def _options(monkeypatch):
    world = village_world()
    state = build_initial_state(world, "camp-1")
    monkeypatch.setattr(rea, "_load_world_for_campaign", lambda cid: world)
    monkeypatch.setattr(rea, "_load_state_for_campaign", lambda cid: state)
    return world, state


def test_locked_door_option_is_filtered(monkeypatch):
    _options(monkeypatch)
    kept = rea._executable_options(
        "camp-1",
        [
            {"action": "open the warehouse door"},
            {"action": "go to warehouse"},
            {"action": "look"},
        ],
    )
    actions = [item["action"] for item in kept]
    assert actions == ["look"], actions


def test_unknown_target_option_is_filtered_before_rules(monkeypatch):
    _options(monkeypatch)
    kept = rea._executable_options(
        "camp-1", [{"action": "take the silver charm"}, {"action": "look"}]
    )
    assert [item["action"] for item in kept] == ["look"]


def test_verification_failure_does_not_publish_unchecked_options(monkeypatch):
    world = village_world()
    state = build_initial_state(world, "camp-1")
    monkeypatch.setattr(rea, "_load_world_for_campaign", lambda cid: world)
    monkeypatch.setattr(rea, "_load_state_for_campaign", lambda cid: state)

    class Broken:
        def parse(self, *args, **kwargs):
            raise RuntimeError("parser exploded")

    # Imported inside the function, so patch the module attribute the import sees.
    import app.services.text_action_service as tas

    monkeypatch.setattr(tas, "TextActionParser", Broken)
    assert rea._executable_options("camp-1", [{"action": "look"}]) == []


def test_missing_state_publishes_nothing(monkeypatch):
    monkeypatch.setattr(rea, "_load_world_for_campaign", lambda cid: None)
    monkeypatch.setattr(rea, "_load_state_for_campaign", lambda cid: None)
    assert rea._executable_options("camp-1", [{"action": "look"}]) == []

def test_stream_payload_can_skip_the_model_call(monkeypatch):
    """The scene frame must not wait for the option model."""
    import asyncio

    monkeypatch.setattr(rea, "suggestions_for_result", lambda *a, **k: [{"action": "look"}])

    async def boom(*a, **k):
        raise AssertionError("model must not be called for the first frame")

    monkeypatch.setattr(rea, "_augment_payload_with_model", boom)
    payload = asyncio.run(
        rea._text_action_payload_async("camp-1", {"result": {}}, include_model=False)
    )
    assert payload["suggestions"] == [{"action": "look"}]
    assert "suggestions_source" not in payload


def test_model_options_replace_rules_and_report_source(monkeypatch):
    import asyncio

    from app.services import suggestions as suggestions_mod
    from app.services import suggestions_model

    _options(monkeypatch)
    monkeypatch.setattr(rea, "_campaign_language", lambda cid: "en")
    monkeypatch.setattr(rea, "_turn_router", lambda: object())
    monkeypatch.setattr(suggestions_mod, "room_guidance", lambda world, state, language="en": {})
    monkeypatch.setattr(suggestions_mod, "allowed_targets", lambda guidance: set())

    async def fake_model(router, guidance, fallback=(), stats=None, **kwargs):
        return [{"action": "look"}]

    monkeypatch.setattr(suggestions_model, "model_suggestions", fake_model)
    payload = {"result": {}, "suggestions": [{"action": "wait"}]}
    out = asyncio.run(rea._augment_payload_with_model("camp-1", payload))
    actions = [item["action"] for item in out["suggestions"]]
    # The kept model option comes first; rules fill the remaining count.
    assert actions[0] == "look"
    assert "wait" in actions
    assert out["suggestions_source"] == "model"


def test_a_missing_router_is_reported_as_rules_only(monkeypatch):
    import asyncio

    from app.services import suggestions as suggestions_mod

    _options(monkeypatch)
    monkeypatch.setattr(rea, "_campaign_language", lambda cid: "en")
    monkeypatch.setattr(rea, "_turn_router", lambda: None)
    monkeypatch.setattr(suggestions_mod, "room_guidance", lambda world, state, language="en": {})

    payload = {"result": {}, "suggestions": [{"action": "wait"}]}
    out = asyncio.run(rea._augment_payload_with_model("camp-1", payload))
    # The rules list is untouched, and the reason is stated instead of faked.
    assert out["suggestions"] == [{"action": "wait"}]
    assert out["suggestions_source"] == "rules_no_model"


def test_a_broken_option_layer_is_counted_not_hidden(monkeypatch):
    import asyncio

    from app.services import suggestions as suggestions_mod
    from app.services import suggestions_model

    _options(monkeypatch)
    monkeypatch.setattr(rea, "_campaign_language", lambda cid: "en")
    monkeypatch.setattr(rea, "_turn_router", lambda: object())
    monkeypatch.setattr(suggestions_mod, "room_guidance", lambda world, state, language="en": {})

    async def boom(*a, **k):
        raise RuntimeError("option model is gone")

    monkeypatch.setattr(suggestions_model, "model_suggestions", boom)
    before = rea.suggestion_diagnostics()["outcomes"].get("rules_error", 0)
    payload = {"result": {}, "suggestions": [{"action": "wait"}]}
    out = asyncio.run(rea._augment_payload_with_model("camp-1", payload))
    assert out["suggestions"] == [{"action": "wait"}]
    assert out["suggestions_source"] == "rules_error"
    after = rea.suggestion_diagnostics()
    assert after["outcomes"]["rules_error"] == before + 1
    assert "option model is gone" in after["last_error"]


def test_the_suggestion_diagnostics_endpoint_serves_the_counts(client):
    resp = client.get("/api/v1/diagnostics/suggestions")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body["outcomes"], dict)
    assert body["total"] == sum(body["outcomes"].values())
    assert "rules_error" in body["meaning"]
