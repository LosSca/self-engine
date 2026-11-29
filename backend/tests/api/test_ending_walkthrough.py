"""F6 regression: a fresh campaign reaches the ending in four rule actions.

The product claim is that the opening screen offers clickable choices and the
main line (opening -> corridor_cross -> ending_medbay) can be finished without
typing a single free-text action.  Nothing tested that end to end: the unit
tests cover one node at a time, and the UI story badge was only checked by
hand.  This walks the real HTTP surface, with the deterministic narrator, so a
storyline gate that never fires (or fires early) fails here instead of in a
play-test.

The world is the authored orbital-station preset: take the keycard in the
docking bay, open the airlock, step into the corridor, then into the medbay.
That is exactly four actions, and the story badge must be on the last node.
"""
import pytest
from fastapi.testclient import TestClient

from app.services import starter_worlds

API = "/api/v1"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("GAME_STATE_DB_PATH", str(tmp_path / "game_state.db"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "events.db"))
    monkeypatch.setenv("SCENARIO_DB_PATH", str(tmp_path / "scenarios.db"))
    monkeypatch.setenv("ENGINE_GRAPH_MIRROR", "0")
    monkeypatch.setenv("ENGINE_NARRATOR", "template")
    from app.main import app

    return TestClient(app)


def _scenario(client) -> str:
    created = client.post(
        "/api/scenarios/",
        json={
            "title": "轨道站事故",
            "language": "zh",
            "opening_narrative": "气闸在身后合拢，站里没有回应。",
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _world(client, scenario_id: str) -> str:
    document = starter_worlds.build_world_document(
        scenario_id=scenario_id,
        world_id="station_e2e",
        title="轨道站事故",
        summary="一座失去联络的轨道站。",
        language="zh",
        world_type="orbital_station",
    )
    created = client.post(f"{API}/worlds", json=document)
    assert created.status_code == 200, created.text
    return document["world_id"]


def _storyline(client, scenario_id: str) -> None:
    saved = client.put(
        f"{API}/scenarios/{scenario_id}/play-config",
        json={
            "mode": "storyline",
            "storyline": {
                "name": "三章主线",
                "nodes": [
                    {"id": "opening", "title": "开场", "kind": "main"},
                    {
                        "id": "corridor_cross",
                        "title": "穿过走廊",
                        "kind": "main",
                        "prereq": ["opening"],
                        "conditions": [
                            {"kind": "door_open", "target": "dock_hatch"}
                        ],
                    },
                    {
                        "id": "ending_medbay",
                        "title": "医疗舱结局",
                        "kind": "main",
                        "prereq": ["corridor_cross"],
                        "conditions": [
                            {"kind": "at_location", "target": "medbay"}
                        ],
                    },
                ],
            },
        },
    )
    assert saved.status_code == 200, saved.text


def test_four_rule_actions_reach_the_ending(client):
    scenario_id = _scenario(client)
    world_id = _world(client, scenario_id)
    _storyline(client, scenario_id)

    bound = client.post(f"{API}/campaigns/camp-1/world", json={"world_id": world_id})
    assert bound.status_code == 200, bound.text

    # The opening screen already offers the first click: taking the keycard.
    hints = client.get(f"{API}/campaigns/camp-1/suggestions").json()["suggestions"]
    assert any(option.get("target_id") == "keycard" for option in hints), hints

    clicks = [
        ("req-take-keycard", "take", "keycard", ["opening"]),
        ("req-open-airlock", "open", "dock_hatch", ["corridor_cross"]),
        ("req-move-corridor", "move", "corridor", []),
        ("req-move-medbay", "move", "medbay", ["ending_medbay"]),
    ]
    entered: list[str] = []
    for request_id, action, target, expected_new in clicks:
        response = client.post(
            f"{API}/campaigns/camp-1/actions",
            json={
                "campaign_id": "camp-1",
                "request_id": request_id,
                "action": action,
                "target_id": target,
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "applied", body
        assert body["story_nodes_entered"] == expected_new, body
        entered.extend(expected_new)

    assert entered == ["opening", "corridor_cross", "ending_medbay"]

    story = client.get(f"{API}/campaigns/camp-1/story").json()
    assert story["mode"] == "storyline"
    assert story["entered"] == ["opening", "corridor_cross", "ending_medbay"]
    assert story["active"] == "ending_medbay"
    assert story["pending"] == []
    assert story["locked"] == []

    # The badge reads these fields; the state the player sees agrees.
    state = client.get(f"{API}/campaigns/camp-1/state").json()
    assert state["location_id"] == "medbay"
    assert state["story_nodes"] == ["opening", "corridor_cross", "ending_medbay"]
    assert state["version"] == 4
