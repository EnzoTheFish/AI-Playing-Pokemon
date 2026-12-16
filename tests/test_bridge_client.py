"""Testa o cliente Python do bridge contra um servidor TCP falso."""

import socket
import threading

import pytest

from agent.emulator import BridgeEmulator, BridgeError


def fake_server(replies):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    received = []

    def serve():
        conn, _ = srv.accept()
        f = conn.makefile("rw")
        for reply in replies:
            line = f.readline()
            if not line:
                break
            received.append(line.strip())
            f.write(reply + "\n")
            f.flush()
        conn.close()
        srv.close()

    threading.Thread(target=serve, daemon=True).start()
    return srv.getsockname()[1], received


def test_commands_and_errors(tmp_path):
    port, received = fake_server(["OK 7", "OK 120", "OK 515", "OK 0aff", "ERR falha ao salvar"])
    emu = BridgeEmulator(port=port, hold_frames=8, wait_frames=24)
    emu.connect(timeout_s=5)
    assert emu.press(["up", "A"]) == 120
    assert emu.read16(0x02031DBC) == 515
    assert emu.read_range(0x02024284, 2) == b"\x0a\xff"
    with pytest.raises(BridgeError):
        emu.save_state(tmp_path / "x.ss0")
    emu.close()
    assert received[0] == "PING"
    assert received[1] == "PRESS 8 24 UP,A"
    assert received[2] == "READ 16 0x2031dbc"
    assert received[3] == "READRANGE 0x2024284 2"
    assert received[4].startswith("SAVESTATE ") and received[4].endswith("x.ss0")


def test_rejects_bad_button():
    emu = BridgeEmulator()
    with pytest.raises(ValueError):
        emu.press(["JUMP"])
