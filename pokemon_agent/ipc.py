"""Comunicacao segura por arquivos entre Python e o script Lua do mGBA."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .actions import Action


class FileIPC:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.state_path = directory / "state.json"
        self.action_path = directory / "action.txt"
        self._action_id = int(time.time() * 1000)
        directory.mkdir(parents=True, exist_ok=True)

    def read_state(self, retries: int = 5) -> dict[str, Any] | None:
        for _ in range(retries):
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and "frame" in data:
                    return data
            except (FileNotFoundError, json.JSONDecodeError, OSError):
                pass
            time.sleep(0.03)
        return None

    def wait_for_fresh_state(self, timeout: float) -> dict[str, Any]:
        started = time.monotonic()
        initial_mtime = self._mtime()
        while time.monotonic() - started < timeout:
            state = self.read_state()
            current_mtime = self._mtime()
            if state and current_mtime and current_mtime != initial_mtime:
                return state
            time.sleep(0.25)
        raise TimeoutError(
            "O mGBA nao esta enviando estado. No emulador, abra Tools > Scripting, "
            "carregue script/pokemon.lua e mantenha a ROM em execucao."
        )

    def send_action(self, action: Action) -> int:
        self._action_id += 1
        payload = f"{self._action_id}|{action.button}|{action.frames}\n"
        temporary = self.action_path.with_suffix(".tmp")
        temporary.write_text(payload, encoding="ascii")
        for attempt in range(12):
            try:
                os.replace(temporary, self.action_path)
                break
            except PermissionError:
                if attempt == 11:
                    raise
                time.sleep(0.01 * (attempt + 1))
        return self._action_id

    def clear_action(self) -> None:
        self.send_action(Action("WAIT", 1, "encerramento"))

    def _mtime(self) -> int | None:
        try:
            return self.state_path.stat().st_mtime_ns
        except FileNotFoundError:
            return None
