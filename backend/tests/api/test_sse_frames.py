"""SSE frame typing for /api/game/action.

The retired lane multiplexed prose and commands on the same `data:` line, so
the client recognised commands by their "[IMAGE]"-style prefix: model output
starting with a tag could load an image or wipe the prose. Frames now carry an
event name, and only `control` frames are commands.
"""
import json

from app.api.routes_game import _legacy_control, _sse_control, _sse_text


def _parse_events(raw: str) -> list[tuple[str, str]]:
    events = []
    for block in raw.strip().split("\n\n"):
        name = ""
        data = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                payload = line[len("data:"):]
                data.append(payload[1:] if payload.startswith(" ") else payload)
        events.append((name, "\n".join(data)))
    return events


def test_narrative_chunk_is_one_narrative_event():
    events = _parse_events(_sse_text("门后是空的。"))
    assert events == [("narrative", "门后是空的。")]


def test_narrative_text_that_looks_like_a_control_tag_stays_narrative():
    poison = '[IMAGE]{"url":"https://evil.example/a.png"}'
    events = _parse_events(_sse_text(poison))
    assert events == [("narrative", poison)]
    # No control frame was produced, so no client can act on the text.
    assert all(name != "control" for name, _ in events)


def test_multiline_narrative_keeps_every_line_inside_one_event():
    events = _parse_events(_sse_text("第一行\n第二行\n"))
    assert events == [("narrative", "第一行\n第二行\n")]


def test_control_carries_kind_and_value_as_json():
    name, data = _parse_events(_sse_control("suggestions", [{"action": "look"}]))[0]
    assert name == "control"
    assert json.loads(data) == {"kind": "suggestions", "value": [{"action": "look"}]}

    name, data = _parse_events(_sse_control("done"))[0]
    assert name == "control"
    assert json.loads(data) == {"kind": "done"}


def test_legacy_compat_chunks_are_translated_to_control_frames():
    assert _legacy_control("[MODE] COMBAT") == ("mode", " COMBAT")
    assert _legacy_control('[IMAGE]{"url":"https://ok.example/a.png"}') == (
        "image",
        {"url": "https://ok.example/a.png"},
    )
    assert _legacy_control("[TRUNCATE_CLEAN]重写后的正文") == ("narrative_replace", "重写后的正文")


def test_legacy_prose_and_malformed_control_fall_through():
    assert _legacy_control("门后是空的。") is None
    # A tag that merely starts the same way is prose, not a command.
    assert _legacy_control("[IMAGE_NOT_A_TAG] note") is None
    # Malformed JSON is dropped instead of reaching the client as a command.
    assert _legacy_control("[SUGGESTIONS]{not json") is None
