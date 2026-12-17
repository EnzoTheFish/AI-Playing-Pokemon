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


# Caixa de texto: no FireRed as falas e placas aparecem numa caixa quase branca na
# parte de baixo da tela. Medido nas rodadas 16 e 17: com a caixa aberta, 58% a 72%
# dessa faixa é quase branca; no mapa de Pallet Town e da casa, menos de 7%.
TEXT_BAND = (4, 112, 236, 158)   # x0, y0, x1, y1 na tela de 240x160
TEXT_WHITE = 235                 # R, G e B acima disso = "quase branco"


def text_box_fraction(png_path: Path) -> float:
    """Fração (0 a 1) da faixa de baixo da tela que é quase branca."""
    with Image.open(png_path) as im:
        band = im.convert("RGB").resize(THUMB_SIZE, Image.BOX).crop(TEXT_BAND)
    r, g, b = (ch.point(lambda v: 255 if v > TEXT_WHITE else 0) for ch in band.split())
    white = ImageChops.multiply(ImageChops.multiply(r, g), b)
    return white.histogram()[255] / (band.size[0] * band.size[1])


def text_box_open(png_path: Path, min_fraction: float) -> bool:
    return min_fraction > 0 and text_box_fraction(png_path) >= min_fraction


def describe_cut(done: list[str], skipped: list[str]) -> str:
    """Texto para o agente quando paramos as teclas porque a conversa fechou."""
    return (f"Na sua última jogada a caixa de texto fechou depois de [{' '.join(done)}]. "
            f"Não apertei o resto [{' '.join(skipped)}], porque um A a mais de frente para alguém "
            "começa a mesma conversa de novo. Se a fala que você vê se repete do começo, "
            "a conversa já acabou: siga em frente.")


# Grade de quadrados: no mapa do FireRed cada passo anda um quadrado de 16x16 pixels,
# e a câmera deixa o personagem sempre no mesmo quadrado da tela: x 112-127 e y 72-87.
# As colunas começam em x = 0; as linhas começam em y = 8, então sobra meia linha em
# cima e meia embaixo. Conferido no emulador (cercas, flores, tapete da porta).
TILE = 16
GRID_Y0 = 8
PLAYER_X, PLAYER_Y = 112, 72
GRID_MARGIN = 22  # borda (em pixels da imagem ampliada) onde vão os números

GRID_NOTE = ("A imagem tem uma grade por cima do jogo: cada quadrado é um passo. "
             "Os números na borda dizem a quantos passos cada coluna e cada linha estão do "
             "seu personagem (0 é onde ele está; negativo é à esquerda ou acima). "
             "Use a grade para contar os passos até portas, pessoas e passagens antes de andar. "
             "Ela vale para o mapa; em menus e batalhas, ignore.")


def draw_grid(img: Image.Image, scale: int) -> Image.Image:
    """Desenha a grade e os números de distância numa borda, sem cobrir o jogo.

    img já vem ampliada (scale vezes a tela de 240x160).
    """
    from PIL import ImageDraw, ImageFont

    scale = max(1, scale)
    step = TILE * scale
    w, h = img.size
    m = GRID_MARGIN
    out = Image.new("RGB", (w + m, h + m), (255, 255, 255))
    game = img.convert("RGBA")
    overlay = Image.new("RGBA", game.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    for x in range(0, w + 1, step):
        d.line([(x, 0), (x, h)], fill=(0, 0, 0, 70))
    for y in range(GRID_Y0 * scale, h + 1, step):
        d.line([(0, y), (w, y)], fill=(0, 0, 0, 70))
    px, py = PLAYER_X * scale, PLAYER_Y * scale
    d.rectangle([px, py, px + step - 1, py + step - 1], outline=(255, 0, 0, 160))
    out.paste(Image.alpha_composite(game, overlay).convert("RGB"), (m, m))
    try:
        font = ImageFont.load_default(size=max(10, 6 * scale))
    except TypeError:  # Pillow antigo
        font = ImageFont.load_default()
    t = ImageDraw.Draw(out)
    for x0 in range(0, w, step):
        n = (x0 - px) // step
        t.text((m + x0 + step // 2, m // 2), str(n), fill=(200, 0, 0) if n == 0 else (0, 0, 0),
               font=font, anchor="mm")
    for y0 in range(GRID_Y0 * scale - step, h, step):
        top, bottom = max(0, y0), min(h, y0 + step)
        n = (y0 - py) // step
        t.text((m // 2, m + (top + bottom) // 2), str(n), fill=(200, 0, 0) if n == 0 else (0, 0, 0),
               font=font, anchor="mm")
    return out
