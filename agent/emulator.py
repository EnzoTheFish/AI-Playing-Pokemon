"""Conversa com o mGBA (pelo bridge.lua) ou com um emulador falso.

Os dois têm a mesma interface, então o loop do agente não sabe qual está
usando:

    press(buttons), wait(frames), screenshot(path), read8/16/32(addr),
    read_range(addr, n), save_state(path), load_state(path), info(), close()
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from pathlib import Path

from .config import ROOT, resolve

BUTTONS = ("A", "B", "SELECT", "START", "RIGHT", "LEFT", "UP", "DOWN", "R", "L", "WAIT")
DIRECTIONS = ("RIGHT", "LEFT", "UP", "DOWN")


def split_by_hold(names: list[str]) -> list[list[str]]:
    """['UP','UP','A','LEFT'] -> [['UP','UP'], ['A'], ['LEFT']]"""
    groups: list[list[str]] = []
    for name in names:
        if groups and (groups[-1][0] in DIRECTIONS) == (name in DIRECTIONS):
            groups[-1].append(name)
        else:
            groups.append([name])
    return groups


class BridgeError(RuntimeError):
    pass


class BridgeEmulator:
    """Cliente TCP do bridge/bridge.lua."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8888,
                 hold_frames: int = 8, wait_frames: int = 24, io_timeout_s: float = 120.0,
                 move_hold_frames: int | None = None):
        self.host = host
        self.port = port
        self.hold_frames = hold_frames
        # Setas ficam apertadas mais tempo: no FireRed um toque curto numa direção nova
        # só vira o personagem; segurando um pouco mais ele vira e anda um quadrado.
        self.move_hold_frames = move_hold_frames or hold_frames
        self.wait_frames = wait_frames
        self.io_timeout_s = io_timeout_s
        self._sock: socket.socket | None = None
        self._file = None

    # -- conexão -----------------------------------------------------------
    def connect(self, timeout_s: float = 30.0, on_wait=None) -> None:
        deadline = time.monotonic() + timeout_s
        last_err: Exception | None = None
        warned = False
        while time.monotonic() < deadline:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=2)
                sock.settimeout(self.io_timeout_s)
                self._sock = sock
                self._file = sock.makefile("rw", encoding="utf-8", newline="\n")
                self.ping()
                return
            except OSError as err:
                last_err = err
                if on_wait and not warned:
                    on_wait()
                    warned = True
                time.sleep(0.5)
        raise BridgeError(
            f"não consegui falar com o bridge em {self.host}:{self.port} ({last_err}). "
            "O mGBA está aberto com o bridge/bridge.lua carregado?"
        )

    def close(self) -> None:
        for obj in (self._file, self._sock):
            try:
                if obj:
                    obj.close()
            except OSError:
                pass
        self._file = None
        self._sock = None

    def _cmd(self, line: str) -> str:
        if not self._file:
            raise BridgeError("bridge não conectado")
        try:
            self._file.write(line + "\n")
            self._file.flush()
            reply = self._file.readline()
        except (OSError, socket.timeout) as err:
            raise BridgeError(f"falha na conexão com o bridge: {err}") from err
        if not reply:
            raise BridgeError("o bridge fechou a conexão")
        reply = reply.strip()
        if reply.startswith("OK"):
            return reply[2:].strip()
        raise BridgeError(f"{line.split()[0]}: {reply}")

    # -- comandos ----------------------------------------------------------
    def ping(self) -> int:
        return int(self._cmd("PING") or 0)

    def info(self) -> str:
        return self._cmd("INFO")

    def press(self, buttons: list[str], hold_frames: int | None = None,
              wait_frames: int | None = None) -> int:
        names = [b.upper() for b in buttons]
        for name in names:
            if name not in BUTTONS:
                raise ValueError(f"botão inválido: {name}")
        if not names:
            return self.ping()
        wait = self.wait_frames if wait_frames is None else wait_frames
        if hold_frames is not None or self.move_hold_frames == self.hold_frames:
            hold = self.hold_frames if hold_frames is None else hold_frames
            return int(self._cmd(f"PRESS {hold} {wait} {','.join(names)}"))
        # Agrupa botões seguidos com o mesmo tempo de aperto (setas x outros).
        frame = 0
        for group in split_by_hold(names):
            hold = self.move_hold_frames if group[0] in DIRECTIONS else self.hold_frames
            frame = int(self._cmd(f"PRESS {hold} {wait} {','.join(group)}"))
        return frame

    def wait(self, frames: int) -> int:
        return int(self._cmd(f"WAIT {int(frames)}"))

    def record_start(self, folder: str | os.PathLike, every: int) -> int:
        """Grava 1 a cada `every` frames enquanto botões são apertados."""
        folder = Path(folder).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        return int(self._cmd(f"RECORD {int(every)} {folder}").split()[1])

    def record_stop(self) -> int:
        return int(self._cmd("RECORD OFF").split()[1])

    def record_pos(self) -> int:
        return int(self._cmd("RECPOS").split()[1])

    def screenshot(self, path: str | os.PathLike) -> Path:
        path = Path(path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._cmd(f"SCREENSHOT {path}")
        # O mGBA grava o arquivo no mesmo frame; espera o arquivo aparecer.
        for _ in range(50):
            if path.exists() and path.stat().st_size > 0:
                break
            time.sleep(0.02)
        return path

    def read8(self, addr: int) -> int:
        return int(self._cmd(f"READ 8 {addr:#x}"))

    def read16(self, addr: int) -> int:
        return int(self._cmd(f"READ 16 {addr:#x}"))

    def read32(self, addr: int) -> int:
        return int(self._cmd(f"READ 32 {addr:#x}"))

    def read_range(self, addr: int, length: int) -> bytes:
        return bytes.fromhex(self._cmd(f"READRANGE {addr:#x} {int(length)}"))

    def save_state(self, path: str | os.PathLike) -> Path:
        path = Path(path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._cmd(f"SAVESTATE {path}")
        return path

    def load_state(self, path: str | os.PathLike) -> None:
        path = Path(path).resolve()
        if not path.exists():
            raise BridgeError(f"savestate não existe: {path}")
        self._cmd(f"LOADSTATE {path}")


class EmulatorProcess:
    """Abre (e fecha) o processo do mGBA conforme o [emulator] do config."""

    def __init__(self, cfg: dict, log_path: Path | None = None):
        self.cfg = cfg
        self.ecfg = cfg["emulator"]
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self._log_fh = None

    def start(self) -> None:
        mode = self.ecfg["mode"]
        if mode in ("attach", "mock"):
            return
        rom = resolve(self.cfg, self.ecfg["rom"])
        if not rom.exists():
            raise FileNotFoundError(
                f"ROM não encontrada em {rom}. Coloque o arquivo .gba da sua cópia do jogo "
                "nesse caminho ou ajuste [emulator].rom no config.toml."
            )
        bridge = ROOT / "bridge" / "bridge.lua"
        env = dict(os.environ)
        env["BRIDGE_PORT"] = str(self.ecfg["port"])
        if mode == "headless":
            binary = resolve(self.cfg, self.ecfg["headless_binary"])
            if not binary.exists():
                raise FileNotFoundError(
                    f"mgba-headless não encontrado em {binary}. Rode scripts/build_mgba_headless.sh "
                    "ou ajuste [emulator].headless_binary."
                )
            env["BRIDGE_LOCKSTEP"] = "1"
            cmd = [str(binary), "-l", "7", "--script", str(bridge), str(rom)]
        elif mode == "gui":
            binary = self.ecfg["gui_binary"]
            cmd = [str(binary)]
            if self.ecfg.get("gui_supports_script_flag"):
                cmd += ["--script", str(bridge)]
            cmd.append(str(rom))
        else:
            raise ValueError(f"[emulator].mode desconhecido: {mode}")
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_fh = open(self.log_path, "ab")
        out = self._log_fh or subprocess.DEVNULL
        self.proc = subprocess.Popen(cmd, env=env, stdout=out, stderr=subprocess.STDOUT)

    def alive(self) -> bool:
        return self.proc is None or self.proc.poll() is None

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        if self._log_fh:
            self._log_fh.close()
            self._log_fh = None


def open_emulator(cfg: dict, log_path: Path | None = None, say=print):
    """Devolve (emulador, processo). Feche os dois no fim."""
    ecfg = cfg["emulator"]
    if ecfg["mode"] == "mock":
        from .mock_emulator import MockEmulator
        return MockEmulator(), EmulatorProcess(cfg)
    proc = EmulatorProcess(cfg, log_path)
    proc.start()
    emu = BridgeEmulator(port=int(ecfg["port"]), hold_frames=int(ecfg["hold_frames"]),
                         wait_frames=int(ecfg["wait_frames"]),
                         move_hold_frames=int(ecfg.get("move_hold_frames") or ecfg["hold_frames"]))
    timeout = float(ecfg.get("connect_timeout_s", 30))
    if ecfg["mode"] in ("gui", "attach"):
        timeout = max(timeout, 300.0)

    def hint():
        if ecfg["mode"] == "gui" and not ecfg.get("gui_supports_script_flag"):
            say("No mGBA, abra Tools > Scripting... > File > Load script e escolha "
                f"{ROOT / 'bridge' / 'bridge.lua'}. Estou esperando a conexão.")
        else:
            say(f"Esperando o bridge na porta {ecfg['port']}...")

    try:
        emu.connect(timeout_s=timeout, on_wait=hint if ecfg["mode"] in ("gui", "attach") else None)
    except Exception:
        proc.stop()
        raise
    return emu, proc


def dump_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
