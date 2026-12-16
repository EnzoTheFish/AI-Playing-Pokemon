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
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

FIRERED_US_10_SHA1 = "41cb23d8dccc8ebd7c649cd8fbb58eeace6e2fdc"


def drive_id(url: str) -> str | None:
    if "google.com" not in url:
        return None
    m = re.search(r"/d/([\w-]{10,})", url) or re.search(r"[?&]id=([\w-]{10,})", url)
    return m.group(1) if m else None


def direct_url(url: str) -> str:
    file_id = drive_id(url)
    if file_id:
        return f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    if "dropbox.com" in url:
        url = re.sub(r"([?&])dl=0", r"\1dl=1", url)
        if "dl=1" not in url:
            url += ("&" if "?" in url else "?") + "dl=1"
    return url


def explain_page(url: str, page: bytes) -> str:
    """Diz por que o link devolveu uma página, sem mostrar o link."""
    low = page[:200_000].lower()
    host = urllib.parse.urlsplit(url).hostname or "?"
    if "/folders/" in url:
        return "o link é de uma PASTA do Drive. Abra a pasta, compartilhe o arquivo da ROM e use o link dele."
    if "google.com" in host and not drive_id(url):
        return f"não reconheci o formato do link do Google ({host}). Use o link de 'Compartilhar > Copiar link' do arquivo."
    if b"accounts.google.com" in low or b"servicelogin" in low or b"you need access" in low or b"request access" in low:
        return "o Google pediu login: o arquivo não está compartilhado como 'qualquer pessoa com o link'."
    if b"quota" in low and b"exceeded" in low:
        return "o Google Drive diz que o limite de downloads do arquivo foi atingido. Tente mais tarde."
    if b"virus" in low:
        return "o Google Drive mostrou o aviso de verificação de vírus em vez do arquivo."
    title = re.search(rb"<title>(.*?)</title>", low, re.S)
    t = title.group(1).decode("utf-8", "replace").strip()[:80] if title else "sem título"
    return f"o link ({host}) devolveu uma página ('{t}'), não um arquivo. No Drive, compartilhe como 'qualquer pessoa com o link'."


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
        print("ERRO: " + explain_page(url, data))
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
