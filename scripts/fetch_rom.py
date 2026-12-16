"""Baixa a ROM a partir do segredo ROM_URL (usado pelo GitHub Actions).

O link nunca é impresso. Aceita link de compartilhamento do Google Drive
("qualquer pessoa com o link"), link do Dropbox ou qualquer link direto.
Aceita .gba ou .zip com um .gba dentro.

Uso: python scripts/fetch_rom.py roms/firered.gba
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

FIRERED_US_10_SHA1 = "41cb23d8dccc8ebd7c649cd8fbb58eeace6e2fdc"


def direct_url(url: str) -> str:
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:.*&)?id=)([\w-]+)", url)
    if m:
        return f"https://drive.usercontent.google.com/download?id={m.group(1)}&export=download&confirm=t"
    if "dropbox.com" in url:
        url = re.sub(r"([?&])dl=0", r"\1dl=1", url)
        if "dl=1" not in url:
            url += ("&" if "?" in url else "?") + "dl=1"
    return url


def extract_rom(data: bytes) -> bytes:
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".gba")]
            if not names:
                raise SystemExit("ERRO: o .zip não tem nenhum arquivo .gba dentro.")
            return zf.read(names[0])
    return data


def main(argv: list[str]) -> int:
    out = Path(argv[1] if len(argv) > 1 else "roms/firered.gba")
    url = os.environ.get("ROM_URL", "").strip()
    if not url:
        print("ERRO: o segredo ROM_URL não está configurado no repositório (veja o README).")
        return 2
    req = urllib.request.Request(direct_url(url), headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read(64 * 1024 * 1024)
    except Exception as err:  # noqa: BLE001 - não mostra o link
        print(f"ERRO: não consegui baixar a ROM ({type(err).__name__}). Confira se o link "
              "está compartilhado como 'qualquer pessoa com o link'.")
        return 2
    if data[:15].lstrip().lower().startswith((b"<!doctype", b"<html")):
        print("ERRO: o link devolveu uma página, não um arquivo. No Google Drive, compartilhe "
              "como 'qualquer pessoa com o link'.")
        return 2
    rom = extract_rom(data)
    if not (1 << 20) <= len(rom) <= (32 << 20):
        print(f"ERRO: o arquivo baixado tem {len(rom)} bytes, não parece uma ROM de GBA.")
        return 2
    code = rom[0xAC:0xB0].decode("ascii", "replace")
    title = rom[0xA0:0xAC].decode("ascii", "replace").strip("\x00 ")
    sha1 = hashlib.sha1(rom).hexdigest()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(rom)
    print(f"ROM baixada: {title} ({code}), {len(rom)} bytes.")
    if sha1 != FIRERED_US_10_SHA1:
        print("AVISO: não é o FireRed americano 1.0 (BPRE). O jogo roda, mas as métricas de "
              "mapa, time e insígnias podem sair erradas.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
