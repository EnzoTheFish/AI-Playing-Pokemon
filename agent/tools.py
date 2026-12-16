"""Ferramentas que a LLM pode chamar, e a validação de cada chamada."""

from __future__ import annotations

from dataclasses import dataclass, field

GAME_BUTTONS = ["A", "B", "START", "SELECT", "UP", "DOWN", "LEFT", "RIGHT", "WAIT"]
MAX_SECTION_LEN = 40
MAX_NOTE_LEN = 1500
MAX_GOAL_LEN = 300
MAX_REASON_LEN = 600

TOOL_DECLARATIONS = [
    {
        "name": "press_buttons",
        "description": (
            "Aperta uma sequência curta de botões do Game Boy Advance, um depois do outro. "
            "WAIT não aperta nada e só deixa o tempo passar."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "buttons": {
                    "type": "array",
                    "items": {"type": "string", "enum": GAME_BUTTONS},
                    "description": "De 1 a 5 botões, na ordem em que devem ser apertados.",
                },
                "reason": {
                    "type": "string",
                    "description": "Por que esses botões, em uma ou duas frases.",
                },
                "speech": {
                    "type": "string",
                    "description": "Opcional: uma fala curta sua em voz alta, como num vídeo.",
                },
            },
            "required": ["buttons", "reason"],
        },
    },
    {
        "name": "update_notes",
        "description": (
            "Escreve nas suas anotações de longo prazo, que você vê em todo turno. "
            "Cada seção guarda um texto; escrever de novo numa seção substitui o texto dela. "
            "Texto vazio apaga a seção."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "section": {"type": "string", "description": "Nome curto da seção, como 'mapa' ou 'licoes'."},
                "text": {"type": "string", "description": "O novo conteúdo da seção."},
            },
            "required": ["section", "text"],
        },
    },
    {
        "name": "set_goal",
        "description": "Troca o seu objetivo atual. Ele aparece no topo de todo turno e nunca é resumido.",
        "parameters": {
            "type": "object",
            "properties": {"goal": {"type": "string", "description": "O objetivo, em uma frase."}},
            "required": ["goal"],
        },
    },
]


@dataclass
class Decision:
    buttons: list[str] = field(default_factory=list)
    reason: str = ""
    speech: str = ""
    note_updates: list[tuple[str, str]] = field(default_factory=list)
    goal: str | None = None
    tool_calls: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def parse_calls(calls: list[dict], max_buttons: int = 5) -> Decision:
    """Valida as chamadas [{name, args}] e monta a decisão do turno."""
    d = Decision(tool_calls=[{"name": c.get("name"), "args": c.get("args") or {}} for c in calls])
    pressed = False
    for call in d.tool_calls:
        name, args = call["name"], call["args"]
        if name == "press_buttons":
            if pressed:
                d.errors.append("press_buttons chamado mais de uma vez; só a primeira valeu.")
                continue
            pressed = True
            raw = args.get("buttons") or []
            if isinstance(raw, str):
                raw = [p for p in raw.replace(",", " ").split() if p]
            buttons = []
            for b in raw:
                b = str(b).strip().upper()
                if b in GAME_BUTTONS:
                    buttons.append(b)
                else:
                    d.errors.append(f"botão inválido ignorado: {b}")
            if len(buttons) > max_buttons:
                d.errors.append(f"mais de {max_buttons} botões; só os {max_buttons} primeiros valeram.")
                buttons = buttons[:max_buttons]
            d.buttons = buttons
            d.reason = str(args.get("reason") or "")[:MAX_REASON_LEN]
            d.speech = str(args.get("speech") or "")[:MAX_REASON_LEN]
        elif name == "update_notes":
            section = str(args.get("section") or "").strip()[:MAX_SECTION_LEN]
            text = str(args.get("text") or "")
            if not section:
                d.errors.append("update_notes sem seção.")
                continue
            if len(text) > MAX_NOTE_LEN:
                d.errors.append(f"nota da seção '{section}' cortada em {MAX_NOTE_LEN} caracteres.")
                text = text[:MAX_NOTE_LEN]
            d.note_updates.append((section, text))
        elif name == "set_goal":
            goal = str(args.get("goal") or "").strip()
            if not goal:
                d.errors.append("set_goal sem objetivo.")
                continue
            d.goal = goal[:MAX_GOAL_LEN]
        else:
            d.errors.append(f"ferramenta desconhecida: {name}")
    if not pressed:
        d.errors.append("nenhum press_buttons neste turno; o jogo só esperou.")
    return d
