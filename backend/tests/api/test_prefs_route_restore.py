"""Startup restores the model route the settings panel persisted."""
import pytest

from app.engines.llm_router import LLMConfig, LLMProvider


@pytest.fixture
def restore_config():
    from app.api.routes_game import _llm

    original = LLMConfig()
    original.primary_provider = _llm.config.primary_provider
    original.primary_model = _llm.config.primary_model
    original.orchestrator_model = _llm.config.orchestrator_model
    original.content_policy = _llm.config.content_policy
    original.temperature = _llm.config.temperature
    original.local_fallback_on_refusal = _llm.config.local_fallback_on_refusal
    yield _llm.config
    _llm.config.primary_provider = original.primary_provider
    _llm.config.primary_model = original.primary_model
    _llm.config.orchestrator_model = original.orchestrator_model
    _llm.config.content_policy = original.content_policy
    _llm.config.temperature = original.temperature
    _llm.config.local_fallback_on_refusal = original.local_fallback_on_refusal


def test_restore_applies_saved_provider_model_and_policy(monkeypatch, restore_config):
    import app.main as main

    monkeypatch.setattr(
        main,
        "_load_prefs",
        lambda: {
            "provider": "anthropic",
            "model": "claude-opus-5",
            "content_policy": "nsfw",
            "temperature": 0.42,
            "local_fallback_on_refusal": True,
        },
    )
    main._restore_route_from_prefs()
    assert restore_config.primary_provider == LLMProvider.ANTHROPIC
    assert restore_config.orchestrator_model == "claude-opus-5"
    assert restore_config.content_policy == "nsfw"
    assert restore_config.temperature == 0.42
    assert restore_config.local_fallback_on_refusal is True


def test_restore_ignores_unknown_provider_but_keeps_policy(monkeypatch, restore_config):
    import app.main as main

    before = restore_config.primary_provider
    monkeypatch.setattr(
        main,
        "_load_prefs",
        lambda: {"provider": "nope", "model": "whatever", "content_policy": "nsfw"},
    )
    main._restore_route_from_prefs()
    assert restore_config.primary_provider == before
    assert restore_config.content_policy == "nsfw"


def test_restore_without_saved_route_leaves_config_alone(monkeypatch, restore_config):
    import app.main as main

    before = (
        restore_config.primary_provider,
        restore_config.orchestrator_model,
        restore_config.content_policy,
    )
    monkeypatch.setattr(main, "_load_prefs", lambda: {"theme": "dark"})
    main._restore_route_from_prefs()
    assert (
        restore_config.primary_provider,
        restore_config.orchestrator_model,
        restore_config.content_policy,
    ) == before


def test_unreadable_prefs_do_not_raise(monkeypatch):
    import app.main as main

    def boom():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(main, "_load_prefs", boom)
    main._restore_route_from_prefs()
