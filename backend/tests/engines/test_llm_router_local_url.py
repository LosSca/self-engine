"""LOCAL_LLM_* written at runtime must win over the settings default."""
import asyncio

from app import config
from app.engines import llm_router


def test_a_runtime_base_url_wins_over_the_non_empty_default(monkeypatch):
    """The default is http://127.0.0.1:8094/v1, and it used to always win.

    Settings are snapshotted at import; the panel and tests write the
    environment afterwards, so the resolver has to consult it first.
    """
    monkeypatch.setattr(config.settings, "local_llm_base_url", "http://127.0.0.1:8094/v1")
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:7777/v1")
    assert config.local_llm_base_url() == "http://127.0.0.1:7777/v1"
    assert llm_router._local_llm_url() == "http://127.0.0.1:7777/v1"


def test_without_an_environment_value_the_settings_value_is_used(monkeypatch):
    monkeypatch.delenv("LOCAL_LLM_BASE_URL", raising=False)
    monkeypatch.setattr(config.settings, "local_llm_base_url", "http://10.0.0.5:9000/v1")
    assert config.local_llm_base_url() == "http://10.0.0.5:9000/v1"
    assert llm_router._local_llm_url() == "http://10.0.0.5:9000/v1"


def test_the_local_model_probe_reads_the_same_value(monkeypatch):
    """The editor's probe must not report a different URL than the router uses."""
    from app.api import routes_engine_authoring_body as body

    monkeypatch.setattr(config.settings, "local_llm_base_url", "http://127.0.0.1:8094/v1")
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    status = asyncio.run(body.local_model_status())
    assert status.base_url == "http://127.0.0.1:9/v1"


def test_settings_endpoint_reports_the_runtime_url(client, monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:7777/v1")
    resp = client.get("/api/settings")
    assert resp.status_code == 200, resp.text
    assert resp.json()["local_base_url"] == "http://127.0.0.1:7777/v1"
