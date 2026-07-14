"""Contrato de acoes aceitas pelo emulador."""

from __future__ import annotations

from dataclasses import dataclass


VALID_BUTTONS = frozenset(
    {"A", "B", "SELECT", "START", "RIGHT", "LEFT", "UP", "DOWN", "R", "L", "WAIT"}
)


@dataclass(frozen=True, slots=True)
class Action:
    button: str
    frames: int = 8
    reason: str = ""

    def __post_init__(self) -> None:
        button = self.button.upper().strip()
        if button not in VALID_BUTTONS:
            raise ValueError(f"Botao invalido: {self.button!r}")
        object.__setattr__(self, "button", button)
        object.__setattr__(self, "frames", max(1, min(int(self.frames), 120)))
