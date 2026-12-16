"""Checkpoints: savestate do emulador + estado do agente, para retomar depois.

O savestate é do harness, não do agente: o save normal do jogo (menu Save)
continua sendo uma escolha dela.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def save_checkpoint(run_dir: Path, emu, agent_state: dict, turn: int, reason: str) -> Path:
    ck_dir = Path(run_dir) / "checkpoints" / f"turn_{turn:06d}"
    ck_dir.mkdir(parents=True, exist_ok=True)
    emu.save_state(ck_dir / "state.ss0")
    _write_json(ck_dir / "agent.json", agent_state)
    _write_json(Path(run_dir) / "checkpoints" / "latest.json",
                {"turn": turn, "dir": ck_dir.name, "reason": reason})
    return ck_dir


def latest_checkpoint(run_dir: Path) -> Path | None:
    latest = Path(run_dir) / "checkpoints" / "latest.json"
    if not latest.exists():
        return None
    info = json.loads(latest.read_text(encoding="utf-8"))
    path = Path(run_dir) / "checkpoints" / info["dir"]
    return path if (path / "agent.json").exists() else None


def load_checkpoint(ck_dir: Path, emu) -> dict:
    emu.load_state(Path(ck_dir) / "state.ss0")
    return json.loads((Path(ck_dir) / "agent.json").read_text(encoding="utf-8"))


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
