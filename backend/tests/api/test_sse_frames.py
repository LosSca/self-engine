"""SSE frame typing for /api/game/action.

Prose and commands must not share a line: the client recognises commands only
by their frame name, so model output that starts with an "[IMAGE]"-style tag
stays prose instead of loading an image or wiping the text.
"""
import json

from app.api.routes_game import _sse_control, _sse_text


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
