from agent.memory import MAX_NOTES_CHARS, AgentState, Memory
from agent.tools import Decision


def test_render_and_apply():
    m = Memory(AgentState(), history_turns=2, summary_every=3, loop_threshold=3, loop_window=5)
    m.apply(Decision(goal="achar a saída", note_updates=[("mapa", "escada à direita")]))
    for t in range(1, 4):
        m.record({"turn": t, "buttons": ["UP"], "reason": f"r{t}"})
    text = m.render(4, stuck_count=1)
    assert "achar a saída" in text and "escada à direita" in text
    assert "t1:" not in text and "t3:" in text  # só os 2 últimos
    assert m.summary_due()
    m.apply_summary("resumo")
    assert not m.summary_due() and m.s.summary == "resumo"


def test_stuck_warning_and_feedback():
    m = Memory(AgentState(), loop_threshold=3, loop_window=5)
    for _ in range(3):
        n = m.observe_screen("abc")
    m.s.feedback = ["erro x"]
    text = m.render(5, stuck_count=n)
    assert "preso" in text and "erro x" in text


def test_notes_cap_and_delete():
    m = Memory(AgentState())
    problems = m.apply(Decision(note_updates=[("a", "x" * (MAX_NOTES_CHARS + 10))]))
    assert problems and "a" not in m.s.notes
    m.apply(Decision(note_updates=[("b", "ok")]))
    m.apply(Decision(note_updates=[("b", "")]))
    assert "b" not in m.s.notes
