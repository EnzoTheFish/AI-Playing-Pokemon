"""Analise minima das capturas PNG do mGBA, sem dependencias externas."""

from __future__ import annotations

import hashlib
import struct
import zlib
from pathlib import Path
from typing import NamedTuple


class ScreenAnalysis(NamedTuple):
    screen_type: str
    content_fingerprint: str | None
    capture_revision: int | None


def detect_screen(path: Path) -> str:
    """Reconhece telas estruturais; retorna ``unknown`` quando nao ha certeza."""
    try:
        width, height, channels, rows = _read_png(path)
    except (OSError, ValueError, struct.error, zlib.error):
        return "unknown"
    if width != 240 or height != 160 or channels < 3:
        return "unknown"

    return _detect_structural_screen(rows, channels)


def analyze_screen(path: Path) -> ScreenAnalysis:
    """Cria uma assinatura que ignora setas, cursores e animacoes do cenario."""
    try:
        width, height, channels, rows = _read_png(path)
        revision = path.stat().st_mtime_ns
    except (OSError, ValueError, struct.error, zlib.error):
        return ScreenAnalysis("unknown", None, None)
    if width != 240 or height != 160 or channels < 3:
        return ScreenAnalysis("unknown", None, revision)

    screen_type = _detect_structural_screen(rows, channels)
    # No teclado, observa o campo do nome e ignora o cursor a esquerda.
    # Nas demais telas, observa o texto da caixa inferior e ignora a seta a direita.
    if screen_type == "name_entry":
        box = (85, 15, 185, 68)
    elif screen_type == "gender_select":
        # Observa BOY/GIRL, mas deixa o triangulo animado fora do recorte.
        box = (146, 69, 216, 104)
    else:
        box = (12, 108, 200, 154)
    left, top, right, bottom = box
    semantic_pixels = bytearray()
    for y in range(top, bottom):
        row = rows[y]
        packed = 0
        bit_count = 0
        for x in range(left, right):
            offset = x * channels
            r, g, b = row[offset : offset + 3]
            # Letras e contornos sao escuros. A cor exata pode oscilar sem alterar o texto.
            channels_spread = max(int(r), int(g), int(b)) - min(int(r), int(g), int(b))
            is_dark = (int(r) + int(g) + int(b)) < 510 and channels_spread < 80
            packed = (packed << 1) | int(is_dark)
            bit_count += 1
            if bit_count == 8:
                semantic_pixels.append(packed)
                packed = 0
                bit_count = 0
        if bit_count:
            semantic_pixels.append(packed << (8 - bit_count))
    fingerprint = hashlib.sha256(semantic_pixels).hexdigest()[:16]
    return ScreenAnalysis(screen_type, fingerprint, revision)


def _detect_structural_screen(rows: list[bytes], channels: int) -> str:
    total = 0
    blue = 0
    for y in range(70, 145):
        row = rows[y]
        for x in range(20, 180):
            offset = x * channels
            r, g, b = row[offset : offset + 3]
            total += 1
            if 40 <= r <= 170 and 90 <= g <= 205 and 120 <= b <= 230:
                blue += 1

    side_total = 0
    side_white = 0
    for y in range(70, 155):
        row = rows[y]
        for x in range(185, 239):
            offset = x * channels
            r, g, b = row[offset : offset + 3]
            side_total += 1
            if r >= 220 and g >= 220 and b >= 220:
                side_white += 1

    # O menu BOY/GIRL e o teclado de nome compartilham o fundo azul e uma area
    # clara a direita. A caixa larga e neutra "YOUR NAME?" no topo e o sinal
    # que separa definitivamente as duas telas.
    prompt_total = 0
    prompt_white = 0
    for y in range(25, 63):
        row = rows[y]
        for x in range(40, 215):
            offset = x * channels
            r, g, b = row[offset : offset + 3]
            prompt_total += 1
            # O interior da caixa de nome e branco puro. O fundo verde-claro
            # do Professor Oak parece neutro, mas nao chega a 250 nos 3 canais.
            if r >= 250 and g >= 250 and b >= 250:
                prompt_white += 1

    has_blue_panel_and_right_menu = bool(
        total
        and side_total
        and blue / total >= 0.65
        and side_white / side_total >= 0.15
    )
    if not has_blue_panel_and_right_menu:
        return "unknown"

    has_name_prompt = bool(
        prompt_total and prompt_white / prompt_total >= 0.68
    )
    return "name_entry" if has_name_prompt else "gender_select"


def _read_png(path: Path) -> tuple[int, int, int, list[bytes]]:
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")

    offset = 8
    width = height = bit_depth = color_type = interlace = 0
    compressed = bytearray()
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        kind = data[offset + 4 : offset + 8]
        payload = data[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            break

    if bit_depth != 8 or color_type not in (2, 6) or interlace != 0:
        raise ValueError("unsupported PNG format")
    channels = 3 if color_type == 2 else 4
    stride = width * channels
    raw = zlib.decompress(bytes(compressed))
    rows: list[bytes] = []
    cursor = 0
    previous = bytearray(stride)
    for _ in range(height):
        filter_type = raw[cursor]
        cursor += 1
        scanline = bytearray(raw[cursor : cursor + stride])
        cursor += stride
        reconstructed = bytearray(stride)
        for index, value in enumerate(scanline):
            left = reconstructed[index - channels] if index >= channels else 0
            up = previous[index]
            up_left = previous[index - channels] if index >= channels else 0
            if filter_type == 0:
                predictor = 0
            elif filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = up
            elif filter_type == 3:
                predictor = (left + up) // 2
            elif filter_type == 4:
                predictor = _paeth(left, up, up_left)
            else:
                raise ValueError("unknown PNG filter")
            reconstructed[index] = (value + predictor) & 0xFF
        rows.append(bytes(reconstructed))
        previous = reconstructed
    return width, height, channels, rows


def _paeth(left: int, up: int, up_left: int) -> int:
    estimate = left + up - up_left
    left_distance = abs(estimate - left)
    up_distance = abs(estimate - up)
    diagonal_distance = abs(estimate - up_left)
    if left_distance <= up_distance and left_distance <= diagonal_distance:
        return left
    return up if up_distance <= diagonal_distance else up_left
