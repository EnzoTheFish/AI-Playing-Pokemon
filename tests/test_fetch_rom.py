import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_rom  # noqa: E402


def fake_rom(code=b"BPRE"):
    data = bytearray(2 << 20)
    data[0xA0:0xAC] = b"POKEMON FIRE"
    data[0xAC:0xB0] = code
    return bytes(data)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def run(monkeypatch, tmp_path, payload, url="https://example.com/rom"):
    seen = {}

    def urlopen(req, timeout=0):
        seen["url"] = req.full_url
        if isinstance(payload, Exception):
            raise payload
        return FakeResp(payload)

    monkeypatch.setattr(fetch_rom.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("ROM_URL", url)
    out = tmp_path / "rom.gba"
    code = fetch_rom.main(["x", str(out)])
    return code, out, seen


def test_drive_link_becomes_direct():
    url = fetch_rom.direct_url("https://drive.google.com/file/d/1AbC-d_9xYz/view?usp=sharing")
    assert url == "https://drive.usercontent.google.com/download?id=1AbC-d_9xYz&export=download&confirm=t"
    assert "dl=1" in fetch_rom.direct_url("https://www.dropbox.com/s/a/r.gba?dl=0")
    for link in ["https://drive.google.com/file/u/0/d/1AbCdEfGhIjK/view?usp=drivesdk",
                 "https://drive.google.com/open?id=1AbCdEfGhIjK&usp=drive_fs",
                 "https://docs.google.com/uc?export=download&id=1AbCdEfGhIjK"]:
        assert fetch_rom.drive_id(link) == "1AbCdEfGhIjK"


def test_explains_login_page_and_folder():
    login = b"<html><a href='https://accounts.google.com/ServiceLogin'>x</a></html>"
    assert "login" in fetch_rom.explain_page("https://drive.google.com/file/d/1AbCdEfGhIjK/view", login)
    assert "PASTA" in fetch_rom.explain_page("https://drive.google.com/drive/folders/1AbCdEfGhIjK", b"<html>")


def test_plain_rom(monkeypatch, tmp_path, capsys):
    code, out, _ = run(monkeypatch, tmp_path, fake_rom())
    assert code == 0 and out.read_bytes() == fake_rom()
    assert "AVISO" in capsys.readouterr().out  # sha1 não é o da 1.0 real


def test_zip_rom(monkeypatch, tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Pokemon FireRed.gba", fake_rom())
    code, out, _ = run(monkeypatch, tmp_path, buf.getvalue())
    assert code == 0 and out.read_bytes() == fake_rom()


@pytest.mark.parametrize("payload", [b"<!DOCTYPE html><p>entre</p>", b"pequeno", OSError("rede")])
def test_bad_downloads_never_print_url(monkeypatch, tmp_path, capsys, payload):
    secret = "https://drive.google.com/file/d/SEGREDO123/view"
    code, out, _ = run(monkeypatch, tmp_path, payload, url=secret)
    text = capsys.readouterr().out
    assert code == 2 and not out.exists()
    assert "SEGREDO123" not in text and "ERRO" in text


def test_missing_secret(monkeypatch, tmp_path):
    monkeypatch.delenv("ROM_URL", raising=False)
    assert fetch_rom.main(["x", str(tmp_path / "r.gba")]) == 2
