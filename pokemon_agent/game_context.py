"""Inferencia de fase e automacao segura para telas anteriores ao mapa."""

from __future__ import annotations

import hashlib
from collections import deque
from pathlib import Path
from typing import Any

from .actions import Action
from .vision import analyze_screen


_KEYBOARD_ROWS = ("ABCDEF", "GHIJKL", "MNOPQRS", "TUVWXYZ")
_KEYBOARD_POSITIONS = {
    char: (column, row)
    for row, letters in enumerate(_KEYBOARD_ROWS)
    for column, char in enumerate(letters)
}


class GameContextTracker:
    """Adiciona sinais que o modelo nao consegue deduzir apenas das coordenadas."""

    _BOOT_PATTERN = ("START", "A", "A", "A", "A", "A", "START")

    def __init__(self, screenshot_path: Path) -> None:
        self.screenshot_path = screenshot_path
        self._boot_step = 0
        self._last_position: tuple[int, int] | None = None
        self._unchanged_steps = 0
        self._last_screen_hash: str | None = None
        self._last_content_hash: str | None = None
        self._last_capture_revision: int | None = None
        self._screen_stable_steps = 0
        self._name_actions: deque[Action] = deque()
        self._waiting_for_name_exit = False
        self._active_name_role: str | None = None
        self._completed_name_roles: set[str] = set()
        self._player_name = ""
        self._rival_name = ""
        self._gender: str | None = None
        self._gender_actions: deque[Action] = deque()
        self._gender_confirmed = False

    def enrich(self, state: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(state)
        x = int(state.get("playerX", 0) or 0)
        y = int(state.get("playerY", 0) or 0)
        position = (x, y)

        if position == self._last_position:
            self._unchanged_steps += 1
        else:
            self._unchanged_steps = 0
            self._last_position = position

        before_map = position == (0, 0)
        screen_hash = self._screen_hash()
        analysis = analyze_screen(self.screenshot_path)
        screen_changed = bool(screen_hash and screen_hash != self._last_screen_hash)
        is_new_capture = bool(
            analysis.capture_revision
            and analysis.capture_revision != self._last_capture_revision
        )
        if is_new_capture:
            if (
                analysis.content_fingerprint
                and analysis.content_fingerprint == self._last_content_hash
            ):
                self._screen_stable_steps += 1
            else:
                self._screen_stable_steps = 0
            self._last_content_hash = analysis.content_fingerprint
            self._last_capture_revision = analysis.capture_revision
        if screen_hash:
            self._last_screen_hash = screen_hash
        screen_type = analysis.screen_type
        if (
            screen_type != "name_entry"
            and self._waiting_for_name_exit
            and not self._name_actions
            and self._screen_stable_steps >= 1
        ):
            if self._active_name_role:
                self._completed_name_roles.add(self._active_name_role)
            self._active_name_role = None
            self._waiting_for_name_exit = False

        enriched["gameContext"] = {
            "phase": "title_intro_or_name" if before_map else "map_or_gameplay",
            "movementAllowed": not before_map,
            "positionUnchangedSteps": self._unchanged_steps,
            "screenChangedSinceLastDecision": screen_changed,
            "screenFingerprint": screen_hash,
            "contentFingerprint": analysis.content_fingerprint,
            "newCaptureObserved": is_new_capture,
            "screenStableSteps": self._screen_stable_steps,
            "screenType": screen_type,
            "nameRole": self._next_name_role(),
            "guidance": (
                "Ainda nao esta no mapa. Nao use direcoes; avance titulo, dialogos e nome."
                if before_map
                else "Coordenadas validas. Movimento pode ser usado; se a posicao nao mudar, "
                "considere dialogo, menu ou obstaculo."
            ),
        }
        return enriched

    def automatic_action(self, state: dict[str, Any]) -> Action | None:
        context = state.get("gameContext", {})
        if context.get("movementAllowed", True):
            self._boot_step = 0
            return None

        if context.get("screenFingerprint") and self._screen_stable_steps < 1:
            return None
        if self._gender_actions:
            action = self._gender_actions.popleft()
            if not self._gender_actions:
                self._gender_confirmed = True
            return action
        if self._name_actions:
            action = self._name_actions.popleft()
            if action.button == "START":
                self._waiting_for_name_exit = True
            return action
        if context.get("screenType") == "name_entry":
            return None

        button = self._BOOT_PATTERN[self._boot_step % len(self._BOOT_PATTERN)]
        self._boot_step += 1
        reason = (
            "confirmar titulo ou nome durante inicializacao"
            if button == "START"
            else "avancar dialogo ou selecionar opcao inicial"
        )
        return Action(button, 3, reason)

    def needs_gender(self, state: dict[str, Any]) -> bool:
        context = state.get("gameContext", {})
        return bool(
            not context.get("movementAllowed", True)
            and context.get("screenStableSteps", 0) >= 1
            and self._gender is None
            and context.get("screenType") == "gender_select"
        )

    def prepare_gender(self, gender: str) -> None:
        self._gender = "girl" if gender.lower() == "girl" else "boy"
        if self._gender == "girl":
            self._gender_actions.extend(
                (
                    Action("DOWN", 8, "selecionar personagem menina"),
                    Action("A", 6, "confirmar personagem menina"),
                )
            )
        else:
            self._gender_actions.extend(
                (
                    Action("UP", 8, "garantir selecao do personagem menino"),
                    Action("A", 6, "confirmar personagem menino"),
                )
            )

    def needs_name(self, state: dict[str, Any]) -> bool:
        context = state.get("gameContext", {})
        return bool(
            not context.get("movementAllowed", True)
            and context.get("screenType") == "name_entry"
            and context.get("screenStableSteps", 0) >= 1
            and self._gender is not None
            and self._gender_confirmed
            and not self._gender_actions
            and not self._name_actions
            and not self._waiting_for_name_exit
            and self._active_name_role is None
            and self._next_name_role() is not None
        )

    def pending_name_role(self, state: dict[str, Any]) -> str | None:
        return self._next_name_role() if self.needs_name(state) else None

    @property
    def player_name(self) -> str:
        return self._player_name

    def prepare_name(self, name: str, role: str = "player") -> None:
        if role not in ("player", "rival"):
            raise ValueError(f"Papel de nome invalido: {role!r}")
        clean_name = "".join(char for char in name.upper() if "A" <= char <= "Z")[:7]
        if not clean_name:
            clean_name = "BLUE" if role == "rival" else "RED"
        if role == "rival" and clean_name == self._player_name:
            clean_name = "BLUE" if self._player_name != "BLUE" else "GARY"

        self._active_name_role = role
        if role == "player":
            self._player_name = clean_name
        else:
            self._rival_name = clean_name
        label = "rival" if role == "rival" else "protagonista"

        # Apaga qualquer texto criado por tentativas anteriores e volta ao A.
        actions = [Action("B", 2, f"apagar nome anterior do {label}") for _ in range(7)]
        current_column = 0
        current_row = 0
        for char in clean_name:
            target_column, target_row = _KEYBOARD_POSITIONS[char]
            vertical = "DOWN" if target_row > current_row else "UP"
            horizontal = "RIGHT" if target_column > current_column else "LEFT"
            actions.extend(
                Action(vertical, 2, f"mover cursor para {char}")
                for _ in range(abs(target_row - current_row))
            )
            actions.extend(
                Action(horizontal, 2, f"mover cursor para {char}")
                for _ in range(abs(target_column - current_column))
            )
            actions.append(Action("A", 2, f"digitar {char}"))
            current_column, current_row = target_column, target_row
        actions.extend(
            (
                Action("START", 3, f"confirmar nome do {label} {clean_name} (1/2)"),
                Action("START", 3, f"confirmar nome do {label} {clean_name} (2/2)"),
                Action("A", 6, f"aceitar nome do {label} {clean_name} em OK"),
            )
        )
        self._name_actions.extend(actions)

    def _next_name_role(self) -> str | None:
        if "player" not in self._completed_name_roles:
            return "player"
        if "rival" not in self._completed_name_roles:
            return "rival"
        return None

    def _screen_hash(self) -> str | None:
        try:
            return hashlib.sha256(self.screenshot_path.read_bytes()).hexdigest()[:16]
        except OSError:
            return None
