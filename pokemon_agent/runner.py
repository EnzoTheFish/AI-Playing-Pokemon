"""Loop principal: observa o estado, decide e envia uma acao."""

from __future__ import annotations

import time
from typing import Any

from launcher import iniciar_jogo

from .agents import create_agent
from .config import Settings
from .game_context import GameContextTracker
from .ipc import FileIPC


class GameRunner:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ipc = FileIPC(settings.ipc_dir)
        self.agent = create_agent(settings)
        self.context = GameContextTracker(settings.ipc_dir / "screen.png")
        self.history: list[dict[str, Any]] = []

    def run(self, launch_emulator: bool = True, once: bool = False) -> None:
        if launch_emulator:
            iniciar_jogo()
            print("mGBA iniciado.")
        print(f"Aguardando o script Lua (agente: {self.settings.agent})...")
        state = self.context.enrich(
            self.ipc.wait_for_fresh_state(self.settings.state_timeout)
        )
        print("Conexao com o jogo estabelecida. Ctrl+C encerra o agente.")

        try:
            while True:
                newest = self.ipc.read_state()
                if newest is not None:
                    state = self.context.enrich(newest)
                in_bootstrap = not state.get("gameContext", {}).get(
                    "movementAllowed", True
                )
                if self.context.needs_gender(state):
                    chosen_gender = self.agent.choose_gender()
                    self.context.prepare_gender(chosen_gender)
                    print(f"Genero escolhido pelo agente: {chosen_gender}")
                name_role = self.context.pending_name_role(state)
                if name_role == "player":
                    chosen_name = self.agent.choose_name()
                    self.context.prepare_name(chosen_name, role="player")
                    print(f"Nome do protagonista escolhido pelo agente: {chosen_name}")
                elif name_role == "rival":
                    chosen_name = self.agent.choose_rival_name(self.context.player_name)
                    self.context.prepare_name(chosen_name, role="rival")
                    print(f"Nome do rival escolhido pelo agente: {chosen_name}")

                action = self.context.automatic_action(state) if in_bootstrap else None
                decision_source = "bootstrap" if in_bootstrap else self.settings.agent
                if in_bootstrap and action is None:
                    print(
                        f"frame={state.get('frame')} aguardando tela estabilizar "
                        f"(screen={state.get('gameContext', {}).get('screenType')})"
                    )
                    if once:
                        return
                    time.sleep(min(0.25, self.settings.decision_interval))
                    continue
                if action is None:
                    action = self.agent.decide(state, self.history)
                action_id = self.ipc.send_action(action)
                event = {
                    "id": action_id,
                    "frame": state.get("frame"),
                    "playerX": state.get("playerX"),
                    "playerY": state.get("playerY"),
                    "button": action.button,
                    "frames": action.frames,
                    "reason": action.reason,
                    "phase": state.get("gameContext", {}).get("phase"),
                    "source": decision_source,
                }
                self.history.append(event)
                self.history = self.history[-30:]
                print(
                    f"frame={state.get('frame')} pos=({state.get('playerX')},"
                    f"{state.get('playerY')}) phase={event['phase']} "
                    f"-> {action.button}:{action.frames} [{decision_source}: {action.reason}]"
                )
                if once:
                    return
                # Menus do FireRed precisam perceber a liberacao entre pulsos.
                # Intervalos muito agressivos podem transformar ORION em outras letras.
                delay = (
                    max(0.35, self.settings.decision_interval)
                    if in_bootstrap
                    else self.settings.decision_interval
                )
                time.sleep(delay)
        finally:
            self.ipc.clear_action()
