"""Memória do agente em três camadas.

1. Curto prazo: os últimos N turnos em texto (só a tela atual vai como imagem).
2. Anotações: seções de texto que o próprio agente escreve (update_notes) e o
   objetivo atual (set_goal). O objetivo nunca entra no resumo.
3. Resumo: a cada N turnos, a LLM resume o que aconteceu desde o último resumo.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field

MAX_NOTES_CHARS = 6000
MAX_SUMMARY_CHARS = 2500

SUMMARY_SYSTEM = (
    "Você resume o diário de um agente que joga um jogo de Game Boy Advance. "
    "Escreva em português, em até 12 linhas curtas, o que ele descobriu e tentou: lugares, "
    "pessoas, menus, o que funcionou e o que não funcionou. Mantenha fatos úteis do resumo "
    "anterior. Não invente nada que não esteja no diário e não dê dicas sobre o jogo."
)


@dataclass
class AgentState:
    turn: int = 0
    goal: str = ""
    notes: dict[str, str] = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)
    pending_summary: list[dict] = field(default_factory=list)
    summary: str = ""
    screen_hashes: list[str] = field(default_factory=list)
    feedback: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    llm_calls: int = 0
    last_call_cost: float = 0.0
    consecutive_errors: int = 0
    metrics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AgentState":
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


class Memory:
    def __init__(self, state: AgentState, history_turns: int = 15, summary_every: int = 25,
                 loop_threshold: int = 8, loop_window: int = 20):
        self.s = state
        self.history_turns = history_turns
        self.summary_every = summary_every
        self.loop_threshold = loop_threshold
        self.loop_window = loop_window

    # -- anotações e objetivo ---------------------------------------------
    def apply(self, decision) -> list[str]:
        problems: list[str] = []
        if decision.goal:
            self.s.goal = decision.goal
        for section, text in decision.note_updates:
            if not text.strip():
                self.s.notes.pop(section, None)
                continue
            old = self.s.notes.get(section)
            self.s.notes[section] = text
            if self.notes_size() > MAX_NOTES_CHARS:
                if old is None:
                    self.s.notes.pop(section)
                else:
                    self.s.notes[section] = old
                problems.append(
                    f"anotações passaram de {MAX_NOTES_CHARS} caracteres; a seção '{section}' não foi salva. "
                    "Encurte ou apague seções antigas.")
        return problems

    def notes_size(self) -> int:
        return sum(len(k) + len(v) for k, v in self.s.notes.items())

    def notes_markdown(self) -> str:
        lines = ["# Objetivo atual", self.s.goal or "(nenhum)", ""]
        for section, text in self.s.notes.items():
            lines += [f"## {section}", text, ""]
        return "\n".join(lines)

    # -- histórico ----------------------------------------------------------
    def record(self, entry: dict) -> None:
        self.s.history.append(entry)
        self.s.history = self.s.history[-self.history_turns:]
        self.s.pending_summary.append(entry)

    def observe_screen(self, screen_hash: str) -> int:
        """Guarda o hash da tela e devolve quantas vezes ele apareceu na janela."""
        self.s.screen_hashes.append(screen_hash)
        self.s.screen_hashes = self.s.screen_hashes[-self.loop_window:]
        return Counter(self.s.screen_hashes)[screen_hash]

    def stuck(self, screen_hash: str) -> bool:
        return Counter(self.s.screen_hashes)[screen_hash] >= self.loop_threshold

    # -- resumo -------------------------------------------------------------
    def summary_due(self) -> bool:
        return self.summary_every > 0 and len(self.s.pending_summary) >= self.summary_every

    def summary_request(self) -> str:
        lines = ["Resumo anterior:", self.s.summary or "(nenhum)", "", "Diário desde então:"]
        lines += [format_entry(e) for e in self.s.pending_summary]
        return "\n".join(lines)

    def apply_summary(self, text: str) -> None:
        self.s.summary = text.strip()[:MAX_SUMMARY_CHARS]
        self.s.pending_summary = []

    # -- prompt -------------------------------------------------------------
    def render(self, turn: int, stuck_count: int, ram_text: str | None = None,
               motion_warning: str | None = None, cut_note: str | None = None,
               image_note: str | None = None) -> str:
        parts = [f"Turno {turn}."]
        parts += ["", "## Objetivo atual", self.s.goal or "(nenhum ainda; defina um com set_goal)"]
        parts += ["", "## Suas anotações"]
        if self.s.notes:
            for section, text in self.s.notes.items():
                parts += [f"### {section}", text]
        else:
            parts.append("(vazias; use update_notes para guardar o que aprender)")
        parts += ["", "## Resumo do que aconteceu antes", self.s.summary or "(nada ainda)"]
        parts += ["", "## Últimos turnos"]
        parts += [format_entry(e) for e in self.s.history] or ["(este é o primeiro turno)"]
        warnings = []
        if motion_warning:
            warnings.append(motion_warning)
        elif stuck_count >= self.loop_threshold:
            warnings.append(
                f"Esta mesma tela apareceu {stuck_count} vezes nos últimos {len(self.s.screen_hashes)} turnos. "
                "Você parece preso. Pare, pense no que já tentou e tente algo diferente.")
        if cut_note:
            warnings.append(cut_note)
        if self.s.feedback:
            warnings.append("Problemas na sua última resposta: " + " ".join(self.s.feedback))
        if warnings:
            parts += ["", "## Avisos"] + [f"- {w}" for w in warnings]
        if ram_text:
            parts += ["", "## Dados do jogo (modo assistido)", ram_text]
        parts += ["", "A imagem anexa é a tela atual do jogo. Decida o próximo passo e chame press_buttons."]
        if image_note:
            parts.append(image_note)
        return "\n".join(parts)


def format_entry(e: dict) -> str:
    buttons = " ".join(e.get("buttons") or ["WAIT"])
    if e.get("screen_changed"):
        changed = "tela mudou"
    elif e.get("screen_change"):
        changed = "tela quase igual"
    else:
        changed = "tela igual"
    reason = (e.get("reason") or "").replace("\n", " ")
    if len(reason) > 160:
        reason = reason[:157] + "..."
    line = f"- t{e.get('turn')}: [{buttons}] {reason} ({changed})"
    if e.get("cut"):
        line += f" [a caixa de texto fechou; não apertei {' '.join(e['cut'])}]"
    if e.get("goal_changed"):
        line += f" [novo objetivo: {e['goal_changed']}]"
    return line
