"""Leitura do config.toml, com valores padrão e .env."""

from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict = {
    "emulator": {
        "mode": "headless",
        "headless_binary": "tools/mgba/bin/mgba-headless",
        "gui_binary": "mGBA",
        "gui_supports_script_flag": False,
        "rom": "roms/firered.gba",
        "port": 8888,
        "hold_frames": 8,
        "move_hold_frames": 13,
        "wait_frames": 24,
        "settle_frames": 30,
        "start_savestate": "",
        "connect_timeout_s": 30,
    },
    "llm": {
        "provider": "gemini",
        "model": "gemini-3.1-flash-lite",
        # Preço em US$ por 1 milhão de tokens (entrada, saída), por modelo.
        "prices": {
            "gemini-3.1-flash-lite": [0.25, 1.50],
            "gemini-3.5-flash-lite": [0.30, 2.50],
            "gemini-3.6-flash": [0.75, 3.75],
            "gemini-3.8-flash": [0.75, 3.75],
            "gemini-3.1-pro-preview": [2.00, 12.00],
        },
        "thinking_level": "low",
        "include_thoughts": True,
        "temperature": 1.0,
        "max_output_tokens": 1024,
        "timeout_s": 60,
        "max_requests_per_minute": 10,
        "image_scale": 2,
        "max_retries": 4,
    },
    "budget": {
        "max_turns": 200,
        "max_cost_usd": 0.50,
        "monthly_cap_usd": 8.00,
        "stop_on_quota": True,
        "max_minutes": 0,
    },
    "agent": {
        "prompt": "prompts/system_v1.md",
        "mode": "puro",
        "history_turns": 15,
        "summary_every": 25,
        "max_buttons_per_turn": 5,
        "loop_repeat_threshold": 8,
        "loop_window": 20,
        "change_threshold": 0.005,
        "still_turns": 3,
        "circle_window": 12,
        "circle_max_screens": 3,
        "text_box_min": 0.35,
        "text_settle_max_frames": 120,
        "grid": True,
    },
    "run": {
        "runs_dir": "runs",
        "checkpoint_every": 100,
        "notes_snapshot_every": 100,
        "save_frames": True,
        "record_video": True,
        "record_every_frames": 2,
    },
}


def deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | os.PathLike | None = None, overrides: dict | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    cfg_path = Path(path) if path else ROOT / "config.toml"
    if cfg_path.exists():
        with open(cfg_path, "rb") as fh:
            cfg = deep_merge(cfg, tomllib.load(fh))
    if overrides:
        cfg = deep_merge(cfg, overrides)
    cfg["_base_dir"] = str(cfg_path.parent.resolve() if cfg_path.exists() else ROOT)
    return cfg


def resolve(cfg: dict, value: str) -> Path:
    """Caminho relativo ao config.toml (ou absoluto)."""
    p = Path(os.path.expanduser(value))
    return p if p.is_absolute() else Path(cfg["_base_dir"]) / p


def load_dotenv(path: str | os.PathLike | None = None) -> None:
    """Carrega um .env simples (CHAVE=valor) sem sobrescrever o ambiente."""
    env_path = Path(path) if path else ROOT / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
