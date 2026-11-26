"""用户可以在设置页填模型密钥，而不是只能改 .env。"""

from app.db import credential_store


def test_lists_every_provider_without_leaking_keys(client):
    resp = client.get("/api/providers")
    assert resp.status_code == 200
    rows = {row["id"]: row for row in resp.json()["providers"]}
    assert set(rows) == set(credential_store.PROVIDERS)
    for row in rows.values():
        assert "api_key" not in row


def test_saves_a_key_and_only_shows_the_tail(client):
    resp = client.post("/api/providers/deepseek", json={"api_key": "sk-test-12345678"})
    assert resp.status_code == 200
    row = next(r for r in resp.json()["providers"] if r["id"] == "deepseek")
    assert row["configured"] is True
    assert row["source"] == "settings"
    assert row["preview"].endswith("5678")
    assert "sk-test" not in str(resp.json())


def test_rejects_a_base_url_that_is_not_http(client):
    resp = client.post("/api/providers/local", json={"base_url": "127.0.0.1:8094"})
    assert resp.status_code == 400


def test_unknown_provider_is_404(client):
    assert client.post("/api/providers/nope", json={"api_key": "x"}).status_code == 404
    assert client.delete("/api/providers/nope").status_code == 404


def test_clearing_a_key_takes_the_environment_over_again(client, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    client.post("/api/providers/deepseek", json={"api_key": "sk-live-abcdefgh"})
    resp = client.delete("/api/providers/deepseek")
    assert resp.status_code == 200
    row = next(r for r in resp.json()["providers"] if r["id"] == "deepseek")
    assert row["configured"] is False
    assert row["source"] == ""


def test_clearing_a_ui_key_restores_the_environment_key(client, monkeypatch):
    """清除 UI 里填的 key 之后，shell/.env 提供的那把 key 必须原样回来。

    回归：delete() 曾经直接 os.environ.pop(...)，把进程里所有来源的
    DEEPSEEK_API_KEY 一起抹掉 —— 用户点一次「清除」，整个进程到重启前都用不了
    DeepSeek，而 .env 里明明还配着。这里先让环境里有一把 key，再存一把 UI 的，
    再清除，断言回到的是环境里那把，而不是空。
    """
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-from-shell-1234")
    # 快照在 import 期采集；把这条模拟值补进去，等价于“启动时 .env 里就有它”。
    monkeypatch.setitem(credential_store._ENV_AT_STARTUP, "DEEPSEEK_API_KEY", "sk-from-shell-1234")

    client.post("/api/providers/deepseek", json={"api_key": "sk-from-ui-abcd"})
    assert credential_store.os.environ["DEEPSEEK_API_KEY"] == "sk-from-ui-abcd"

    resp = client.delete("/api/providers/deepseek")
    assert resp.status_code == 200
    row = next(r for r in resp.json()["providers"] if r["id"] == "deepseek")
    assert row["source"] == "env"
    assert row["configured"] is True
    assert credential_store.os.environ["DEEPSEEK_API_KEY"] == "sk-from-shell-1234"


def test_clearing_a_key_leaves_other_providers_untouched(client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-env-9999")
    monkeypatch.setitem(credential_store._ENV_AT_STARTUP, "OPENAI_API_KEY", "sk-openai-env-9999")
    client.post("/api/providers/deepseek", json={"api_key": "sk-ds-ui-7777"})

    client.delete("/api/providers/deepseek")

    assert credential_store.os.environ["OPENAI_API_KEY"] == "sk-openai-env-9999"
    assert "DEEPSEEK_API_KEY" not in credential_store.os.environ


def test_test_endpoint_reports_an_error_instead_of_raising(client, monkeypatch):
    async def boom(self, messages, **kwargs):
        raise RuntimeError("no key")

    from app.engines.llm_router import LLMRouter

    monkeypatch.setattr(LLMRouter, "complete", boom)
    resp = client.post("/api/providers/deepseek/test", json={})
    assert resp.status_code == 200
    assert resp.json()["status"] == "error"
    assert "no key" in resp.json()["error"]

def test_rejects_a_cloud_metadata_base_url(client):
    resp = client.post(
        "/api/providers/custom",
        json={"base_url": "http://169.254.169.254/latest/meta-data", "api_key": "x"},
    )
    assert resp.status_code == 400
    assert "元数据" in resp.json()["detail"]


def test_allows_an_ordinary_vendor_base_url(client):
    resp = client.post(
        "/api/providers/custom",
        json={"base_url": "https://vendor.example/v1", "api_key": "sk-1"},
    )
    assert resp.status_code == 200
    client.delete("/api/providers/custom")


def test_a_probe_error_does_not_echo_the_credential(client, monkeypatch):
    async def boom(self, messages, **kwargs):
        raise RuntimeError("401 for Authorization: Bearer sk-live-abcdefgh (api_key=sk-live-abcdefgh)")

    from app.engines.llm_router import LLMRouter

    monkeypatch.setattr(LLMRouter, "complete", boom)
    body = client.post("/api/providers/deepseek/test", json={}).json()
    assert body["status"] == "error"
    assert "sk-live" not in body["error"]
    assert "***" in body["error"]
    assert "401" in body["error"]
