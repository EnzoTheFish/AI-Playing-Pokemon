from agent.emulator import BridgeEmulator, split_by_hold


def test_split_by_hold():
    assert split_by_hold(["UP", "UP", "A", "B", "LEFT"]) == [["UP", "UP"], ["A", "B"], ["LEFT"]]
    assert split_by_hold(["A"]) == [["A"]]


def test_arrows_are_held_longer():
    emu = BridgeEmulator(hold_frames=8, wait_frames=24, move_hold_frames=13)
    sent = []
    emu._cmd = lambda line: sent.append(line) or "100"
    emu.press(["RIGHT", "RIGHT", "A", "UP"])
    assert sent == ["PRESS 13 24 RIGHT,RIGHT", "PRESS 8 24 A", "PRESS 13 24 UP"]
    sent.clear()
    emu.press(["LEFT"], hold_frames=5)
    assert sent == ["PRESS 5 24 LEFT"]
