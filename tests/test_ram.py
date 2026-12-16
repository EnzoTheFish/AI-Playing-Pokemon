from agent import ram
from agent.metrics import MetricsTracker
from agent.mock_emulator import MockEmulator


def test_read_state_and_milestones():
    emu = MockEmulator()
    st = ram.read_state(emu)
    assert st["ready"] and st["map"] == "Casa do jogador 2F" and (st["x"], st["y"]) == (4, 4)
    tracker = MetricsTracker()
    tracker.update(1, st)
    emu.press(["DOWN"] * 5)
    emu.press(["DOWN"] * 9 + ["RIGHT"] * 6 + ["A"])
    st = ram.read_state(emu)
    events = tracker.update(2, st)
    kinds = [e["event"] for e in events]
    assert "marco" in kinds and st["party_count"] == 1
    assert st["party"][0]["nickname"] == "BULBASAUR" and st["party"][0]["level"] == 5
    assert tracker.best_milestone() == "pegou_inicial"


def test_not_ready_on_title():
    class Title:
        def read32(self, addr):
            return 0

    assert ram.read_state(Title()) == {"ready": False}


def test_decode_text():
    assert ram.decode_text(bytes([0xBB, 0xD5, 0xA2, 0xFF, 0xBB])) == "Aa1"
