"""Inicializacao portavel do mGBA e da ROM do projeto."""

from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent
EMULADOR = ROOT / "Emulador" / "mGBA-0.10.5-win64" / "mGBA.exe"
ROM = ROOT / "Roms" / "Pokemon fireRed.gba"


def iniciar_jogo() -> subprocess.Popen[bytes]:
    if not EMULADOR.is_file():
        raise FileNotFoundError(f"Emulador nao encontrado: {EMULADOR}")
    if not ROM.is_file():
        raise FileNotFoundError(f"ROM nao encontrada: {ROM}")

    return subprocess.Popen([str(EMULADOR), str(ROM)], cwd=str(ROOT))
