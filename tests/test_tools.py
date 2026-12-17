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


def test_resume_with_new_model_uses_its_price(tmp_path):
    import json as _json

    import main as cli
    from agent.llm import model_prices
    run = tmp_path / "run"
    run.mkdir()
    old = {"llm": {"provider": "gemini", "model": "gemini-3.1-flash-lite",
                   "price_input_per_m": 0.25, "price_output_per_m": 1.5,
                   "prices": {"gemini-3.8-flash": [0.01, 0.01]}, "timeout_s": 60}}
    (run / "config.json").write_text(_json.dumps({"config": old}))
    cfg = cli.resume_config(cli.parse_args(["--resume", str(run), "--model", "gemini-3.8-flash"]), run)
    assert cfg["llm"]["model"] == "gemini-3.8-flash"
    assert model_prices(cfg["llm"]) == (0.75, 3.75)
    assert cfg["llm"]["timeout_s"] == 120
    same = cli.resume_config(cli.parse_args(["--resume", str(run)]), run)
    assert same["llm"]["model"] == "gemini-3.1-flash-lite"
    assert model_prices(same["llm"]) == (0.25, 1.5)
