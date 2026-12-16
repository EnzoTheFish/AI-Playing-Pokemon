"""Emulador falso para testar o agente sem ROM e sem mGBA.

Ele imita o pedaço da RAM que o agent/ram.py lê, desenha uma tela simples
com Pillow e muda de "mapa" quando o jogador sai pela borda. Não é o
FireRed: serve só para exercitar o loop, os logs, o checkpoint e as
métricas.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from . import ram

GRID_W, GRID_H = 10, 9

# mapa -> {direção: (mapa destino, x, y)}
EXITS = {
    (4, 1): {"DOWN": ((4, 0), 4, 0)},
    (4, 0): {"UP": ((4, 1), 4, 8), "DOWN": ((3, 0), 4, 0)},
    (3, 0): {"UP": ((3, 19), 4, 8), "RIGHT": ((4, 3), 0, 4), "LEFT": ((4, 0), 4, 8)},
    (4, 3): {"LEFT": ((3, 0), 9, 4)},
    (3, 19): {"DOWN": ((3, 0), 4, 0), "UP": ((3, 1), 4, 8)},
    (3, 1): {"DOWN": ((3, 19), 4, 0)},
}

SB1 = 0x0202552C
SB2 = 0x02024588


class MockEmulator:
    def __init__(self):
        self.frame = 0
        self.map = (4, 1)
        self.x, self.y = 4, 4
        self.party: list[dict] = []
        self.badges = 0
        self.money = 3000
        self.message = ""
        self.closed = False
        self.rec_dir: Path | None = None
        self.rec_seq = 0

    # -- interface ---------------------------------------------------------
    def connect(self, *a, **kw):
        return None

    def close(self):
        self.closed = True

    def ping(self) -> int:
        return self.frame

    def info(self) -> str:
        return "MOCK EMULADOR FALSO"

    def press(self, buttons, hold_frames=None, wait_frames=None) -> int:
        for b in buttons:
            self._apply(b.upper())
            self.frame += 32
            self._record()
        return self.frame

    def record_start(self, folder, every: int) -> int:
        self.rec_dir = Path(folder)
        self.rec_dir.mkdir(parents=True, exist_ok=True)
        self.rec_seq = 0
        return 0

    def record_stop(self) -> int:
        self.rec_dir = None
        return self.rec_seq

    def record_pos(self) -> int:
        return self.rec_seq

    def _record(self) -> None:
        if self.rec_dir is not None:
            self.rec_seq += 1
            self.screenshot(self.rec_dir / f"{self.rec_seq:07d}.png")

    def wait(self, frames: int) -> int:
        self.frame += int(frames)
        return self.frame

    def screenshot(self, path) -> Path:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (240, 160), (120, 190, 120))
        d = ImageDraw.Draw(img)
        cw, ch = 240 // GRID_W, 144 // GRID_H
        for gx in range(GRID_W):
            for gy in range(GRID_H):
                d.rectangle([gx * cw, gy * ch, gx * cw + cw - 1, gy * ch + ch - 1], outline=(90, 150, 90))
        d.rectangle([self.x * cw + 4, self.y * ch + 3, self.x * cw + cw - 5, self.y * ch + ch - 4], fill=(200, 40, 40))
        d.rectangle([0, 144, 239, 159], fill=(250, 250, 250))
        d.text((3, 146), f"{ram.map_name(*self.map)} {self.message}"[:38], fill=(0, 0, 0))
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
        return path

    def read8(self, addr: int) -> int:
        return self._mem(addr, 1)[0]

    def read16(self, addr: int) -> int:
        return struct.unpack("<H", self._mem(addr, 2))[0]

    def read32(self, addr: int) -> int:
        return struct.unpack("<I", self._mem(addr, 4))[0]

    def read_range(self, addr: int, length: int) -> bytes:
        return self._mem(addr, length)

    def save_state(self, path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self._state()), encoding="utf-8")
        return path

    def load_state(self, path) -> None:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.frame = data["frame"]
        self.map = tuple(data["map"])
        self.x, self.y = data["x"], data["y"]
        self.party = data["party"]
        self.badges = data["badges"]
        self.money = data["money"]
        self.message = data.get("message", "")

    # -- jogo de mentira ---------------------------------------------------
    def _state(self) -> dict:
        return {"frame": self.frame, "map": list(self.map), "x": self.x, "y": self.y,
                "party": self.party, "badges": self.badges, "money": self.money,
                "message": self.message}

    def _apply(self, button: str) -> None:
        self.message = ""
        moves = {"UP": (0, -1), "DOWN": (0, 1), "LEFT": (-1, 0), "RIGHT": (1, 0)}
        if button in moves:
            dx, dy = moves[button]
            nx, ny = self.x + dx, self.y + dy
            if 0 <= nx < GRID_W and 0 <= ny < GRID_H:
                self.x, self.y = nx, ny
                return
            exit_ = EXITS.get(self.map, {}).get(button)
            if exit_:
                self.map, self.x, self.y = exit_[0], exit_[1], exit_[2]
            return
        if button == "A" and self.map == (4, 3) and not self.party:
            self.party.append({"nickname": "BULBASAUR", "level": 5, "hp": 20, "max_hp": 20})
            self.message = "Voce recebeu um Pokemon!"
        elif button == "A":
            self.message = "..."

    def _mem(self, addr: int, length: int) -> bytes:
        buf = bytearray(length)
        for start, data in self._regions():
            lo, hi = max(addr, start), min(addr + length, start + len(data))
            if lo < hi:
                buf[lo - addr:hi - addr] = data[lo - start:hi - start]
        return bytes(buf)

    def _regions(self) -> list[tuple[int, bytes]]:
        regions = [
            (ram.SAVEBLOCK1_PTR, struct.pack("<I", SB1)),
            (ram.SAVEBLOCK2_PTR, struct.pack("<I", SB2)),
            (SB1 + ram.SB1_POS, struct.pack("<hhbb", self.x, self.y, self.map[0], self.map[1])),
            (SB1 + ram.SB1_MONEY, struct.pack("<I", self.money)),  # chave = 0
            (SB1 + ram.SB1_FLAGS + (ram.FLAG_BADGE01_GET >> 3), bytes([(1 << self.badges) - 1])),
            (SB2 + ram.SB2_ENCRYPTION_KEY, struct.pack("<I", 0)),
            (ram.PARTY_COUNT, bytes([len(self.party)])),
        ]
        for i, mon in enumerate(self.party):
            base = ram.PARTY + i * ram.PARTY_MON_SIZE
            name = bytes(0xBB + ord(c) - ord("A") for c in mon["nickname"][:10]).ljust(10, b"\xff")
            regions.append((base + 0x08, name))
            regions.append((base + 0x54, bytes([mon["level"]])))
            regions.append((base + 0x56, struct.pack("<HH", mon["hp"], mon["max_hp"])))
        return regions

