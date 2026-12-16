"""Teste com o mGBA de verdade. Só roda se você apontar o binário e a ROM:

    MGBA_HEADLESS=tools/mgba/bin/mgba-headless POKEMON_ROM=roms/firered.gba pytest tests/test_bridge_integration.py
"""

import os
from pathlib import Path

import pytest

from agent import ram
from agent.config import load_config
from agent.emulator import open_emulator

BIN = os.environ.get("MGBA_HEADLESS")
ROM = os.environ.get("POKEMON_ROM")

pytestmark = pytest.mark.skipif(not (BIN and ROM and Path(BIN).exists() and Path(ROM).exists()),
                                reason="defina MGBA_HEADLESS e POKEMON_ROM para rodar")


def test_bridge_roundtrip(tmp_path):
    cfg = load_config(overrides={"emulator": {"mode": "headless", "headless_binary": str(Path(BIN).resolve()),
                                              "rom": str(Path(ROM).resolve()), "port": 18765}})
    emu, proc = open_emulator(cfg, log_path=tmp_path / "mgba.log", say=lambda *a: None)
    try:
        assert "BPRE" in emu.info()
        f0 = emu.ping()
        f1 = emu.wait(120)
        assert f1 >= f0 + 120
        f2 = emu.press(["A", "WAIT"], hold_frames=4, wait_frames=6)
        assert f2 >= f1 + 20
        shot = emu.screenshot(tmp_path / "tela.png")
        assert shot.stat().st_size > 100
        state = emu.save_state(tmp_path / "s.ss0")
        before = emu.read_range(0x02000000, 64)
        emu.wait(600)
        emu.load_state(state)
        assert emu.read_range(0x02000000, 64) == before
        assert isinstance(ram.read_state(emu), dict)
        # lockstep: o jogo não anda sozinho entre comandos
        a = emu.ping()
        import time
        time.sleep(0.5)
        assert emu.ping() - a <= 2
    finally:
        emu.close()
        proc.stop()
