"""Compara telas pelos pixels, para o agente saber quando uma jogada não mudou nada.

Só olha a imagem, como um humano olharia: não lê a memória do jogo e não dá dica.
Conta quantos pixels mudaram na tela inteira (240x160). Detalhes pequenos, como a
seta que pisca na caixa de texto, um cursor ou o boneco só virando de lado, mexem
em menos de 0,5% da tela e contam como "quase igual". Uma fala nova mexe em cerca
de 1%, e andar um passo (o mapa inteiro rola) mexe em 20% ou mais.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from PIL import Image, ImageChops

THUMB_SIZE = (240, 160)  # tamanho real da tela do GBA
PIXEL_DELTA = 24  # diferença de cinza (0-255) para um pixel contar como mudado


def thumbnail(png_path: Path) -> Image.Image:
    with Image.open(png_path) as im:
        return im.convert("L").resize(THUMB_SIZE, Image.BOX)


def change_fraction(a: Image.Image, b: Image.Image) -> float:
    """Fração (0 a 1) dos pixels da miniatura que mudaram entre duas telas."""
    diff = ImageChops.difference(a, b).point(lambda v: 255 if v > PIXEL_DELTA else 0)
    return diff.histogram()[255] / (THUMB_SIZE[0] * THUMB_SIZE[1])


def count_distinct(thumbs: list[Image.Image], threshold: float) -> int:
    """Quantas telas diferentes há na lista, juntando as quase iguais."""
    reps: list[Image.Image] = []
    for t in thumbs:
        if not any(change_fraction(t, r) < threshold for r in reps):
            reps.append(t)
    return len(reps)


def describe_attempts(entries: list[dict]) -> str:
    """'LEFT (5x), UP (3x), RIGHT UP' a partir das jogadas do histórico."""
    combos = Counter(" ".join(e.get("buttons") or ["WAIT"]) for e in entries)
    parts = [f"{c} ({n}x)" if n > 1 else c for c, n in combos.most_common()]
    return ", ".join(parts)


def motion_warning(history: list[dict], still_turns: int, circling: tuple[int, int] | None) -> str | None:
    """Aviso para o prompt quando as jogadas não estão mudando a tela.

    history: os últimos turnos (com screen_changed preenchido).
    circling: (jogadas, telas diferentes) quando a tela só alterna entre poucas imagens.
    """
    still = []
    for e in reversed(history):
        if e.get("screen_changed") is not False:
            break
        still.append(e)
    still.reverse()
    if still_turns > 0 and len(still) >= still_turns:
        return (
            f"Suas últimas {len(still)} jogadas não mudaram a tela, ou mudaram só um detalhe pequeno. "
            f"Nesse trecho você tentou: {describe_attempts(still)}. "
            "Se você esperava mais que isso, o que está fazendo não está funcionando: tente algo "
            "diferente do que já fez e anote com update_notes, numa seção \"o que já tentei\", "
            "o que não deu certo aqui.")
    if circling:
        turns, screens = circling
        recent = history[-turns:]
        return (
            f"Nas suas últimas {turns} jogadas a tela só alternou entre {screens} imagens parecidas: "
            f"você parece estar andando em círculo. Nesse trecho você tentou: {describe_attempts(recent)}. "
            "Tente algo diferente do que já fez e anote com update_notes, numa seção "
            "\"o que já tentei\", o que não deu certo aqui.")
    return None
