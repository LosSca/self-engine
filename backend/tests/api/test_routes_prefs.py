"""Cross-browser preferences and partial play-config writes.

设置以前只活在前端 localStorage，换机器就丢；这组用例锁住后端那份唯一的真相，
并确认 API 令牌永远不会被后端回传。
"""

from datetime import datetime

from fastapi.testclient import TestClient


def test_prefs_can_clear_a_numeric_override(client):
    # 设置页的「留空跟随世界/预设」必须真的删掉旧覆盖，而不是留下一个 0。
    r = client.post(
        "/api/prefs",
        json={"narrator_temperature": 1.1, "top_p": 0.9},
    )
    assert r.status_code == 200
    assert r.json()["prefs"]["narrator_temperature"] == 1.1

    cleared = client.post(
        "/api/prefs",
        json={"narrator_temperature": None, "top_p": ""},
    )
    assert cleared.status_code == 200
    stored = cleared.json()["prefs"]
    assert "narrator_temperature" not in stored
    assert "top_p" not in stored


def test_prefs_round_trip_keeps_only_allowed_keys(client):
    r = client.post(
        "/api/prefs",
        json={
            "temperature": 1.1,
            "theme": "dark",
            "default_narrator_prompt": "写得冷一点。",
            "api_token": "should-not-be-stored",
        },
    )
    assert r.status_code == 200
    stored = r.json()["prefs"]
    assert stored["temperature"] == 1.1
    assert stored["theme"] == "dark"
    assert stored["default_narrator_prompt"] == "写得冷一点。"
    assert "api_token" not in stored
    assert client.get("/api/prefs").json()["prefs"] == stored


def test_prefs_rejects_a_write_without_known_keys(client):
    r = client.post("/api/prefs", json={"api_token": "secret"})
    assert r.status_code == 400


def test_settings_endpoint_reads_back_the_global_directive(client):
    client.post("/api/prefs", json={"default_narrator_prompt": "短句。"})
    body = client.get("/api/settings").json()
    assert body["default_narrator_prompt"] == "短句。"
    assert body["prefs"]["default_narrator_prompt"] == "短句。"


def test_play_config_accepts_a_partial_write_of_the_directive_only(client):
    created = client.post(
        "/api/scenarios/",
        json={"title": "雨夜", "opening_narrative": "雨。", "language": "zh"},
    )
    scenario_id = created.json()["id"]
    before = client.get(f"/api/v1/scenarios/{scenario_id}/play-config").json()

    r = client.put(
        f"/api/v1/scenarios/{scenario_id}/play-config",
        json={"narrator_prompt": "这个世界的雨永远不会停。"},
    )
    assert r.status_code == 200
    after = r.json()
    assert after["narrator_prompt"] == "这个世界的雨永远不会停。"
    # 没传的字段必须原样保留，不能被默认值覆盖。
    assert after["mode"] == before["mode"]
    assert after["max_depth"] == before["max_depth"]
    assert after["context_budget_chars"] == before["context_budget_chars"]

def test_prefs_reject_a_non_finite_number(client):
    # 1e400 parses to inf; storing it used to make the response unserialisable.
    r = client.post(
        "/api/prefs",
        content='{"suggestions_temperature": 1e400}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 400
    assert "finite" in r.json()["detail"]


def test_prefs_reject_out_of_range_and_wrong_types(client):
    assert client.post("/api/prefs", json={"suggestions_count": 9}).status_code == 400
    assert client.post("/api/prefs", json={"theme": 5}).status_code == 400
    assert client.post("/api/prefs", json={"nsfw_mode": "yes"}).status_code == 400
    # A valid boundary still round-trips.
    ok = client.post("/api/prefs", json={"suggestions_count": 5, "theme": "dark"})
    assert ok.status_code == 200
    assert ok.json()["prefs"]["suggestions_count"] == 5


def test_settings_reject_a_non_finite_temperature(client):
    r = client.post(
        "/api/settings",
        content='{"temperature": 1e400}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422


def test_get_prefs_reports_the_newest_write_time(client):
    # 前端用这个时间戳判断「后端这份是否比本机新」，没有它旧快照会覆盖刚改的设置。
    fresh = client.get("/api/prefs").json()
    assert fresh["prefs"] == {}
    assert fresh["updated_at"] == ""

    client.post("/api/prefs", json={"theme": "dark"})
    first = client.get("/api/prefs").json()["updated_at"]
    assert first
    assert datetime.fromisoformat(first)

    client.post("/api/prefs", json={"suggestions_count": 4})
    second = client.get("/api/prefs").json()["updated_at"]
    # ISO 8601 的 naive 时间戳按字典序即时间序（同一时区、无时区后缀）。
    assert second >= first
