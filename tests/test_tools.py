from agent.tools import parse_calls


def test_press_and_notes():
    d = parse_calls([
        {"name": "press_buttons", "args": {"buttons": ["up", "A", "X"], "reason": "andar"}},
        {"name": "update_notes", "args": {"section": "mapa", "text": "casa em cima"}},
        {"name": "set_goal", "args": {"goal": "sair de casa"}},
    ])
    assert d.buttons == ["UP", "A"]
    assert d.reason == "andar"
    assert d.note_updates == [("mapa", "casa em cima")]
    assert d.goal == "sair de casa"
    assert any("X" in e for e in d.errors)


def test_limits_and_missing_press():
    d = parse_calls([{"name": "press_buttons", "args": {"buttons": ["A"] * 9, "reason": "r"}}], max_buttons=5)
    assert d.buttons == ["A"] * 5
    d = parse_calls([{"name": "set_goal", "args": {"goal": "x"}}])
    assert d.buttons == []
    assert any("press_buttons" in e for e in d.errors)


def test_buttons_as_string_and_unknown_tool():
    d = parse_calls([{"name": "press_buttons", "args": {"buttons": "UP, UP LEFT", "reason": ""}},
                     {"name": "hack", "args": {}}])
    assert d.buttons == ["UP", "UP", "LEFT"]
    assert any("desconhecida" in e for e in d.errors)
