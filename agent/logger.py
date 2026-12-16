"""Gravação de cada execução em runs/<id>/.

    config.json        configuração usada, modelo, versão do prompt, commit
    turns.jsonl        uma linha por turno (gravada ANTES de apertar os botões)
    frames/000123.png  a tela que a LLM viu em cada turno
    notes.md           anotações atuais do agente
    notes/000100.md    cópia das anotações a cada N turnos
    summaries.jsonl    cada resumo de memória
    events.jsonl       marcos, mapas novos, erros, paradas
    metrics.csv        métricas por turno
    checkpoints/       savestates + estado do agente
"""

from __future__ import annotations

import csv
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

METRIC_FIELDS = [
    "turn", "ts", "map", "x", "y", "maps_visited", "tiles_visited", "party_count",
    "level_sum", "badges", "money", "turns_since_new_map", "cost_usd",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class RunLogger:
    def __init__(self, run_dir: Path):
        self.dir = Path(run_dir)
        self.frames_dir = self.dir / "frames"
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "notes").mkdir(exist_ok=True)
        self._turns = open(self.dir / "turns.jsonl", "a", encoding="utf-8")
        self._events = open(self.dir / "events.jsonl", "a", encoding="utf-8")
        self._summaries = open(self.dir / "summaries.jsonl", "a", encoding="utf-8")
        metrics_path = self.dir / "metrics.csv"
        new_metrics = not metrics_path.exists() or metrics_path.stat().st_size == 0
        self._metrics_fh = open(metrics_path, "a", encoding="utf-8", newline="")
        self._metrics = csv.DictWriter(self._metrics_fh, fieldnames=METRIC_FIELDS, extrasaction="ignore")
        if new_metrics:
            self._metrics.writeheader()
            self._metrics_fh.flush()

    @staticmethod
    def _write(fh, record: dict) -> None:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())

    def turn(self, record: dict) -> None:
        self._write(self._turns, record)

    def event(self, kind: str, turn: int, **data) -> None:
        self._write(self._events, {"ts": now_iso(), "turn": turn, "event": kind, **data})

    def summary(self, turn: int, text: str, cost_usd: float) -> None:
        self._write(self._summaries, {"ts": now_iso(), "turn": turn, "summary": text, "cost_usd": cost_usd})

    def metrics(self, row: dict) -> None:
        self._metrics.writerow(row)
        self._metrics_fh.flush()

    def notes(self, markdown: str, turn: int, snapshot: bool) -> None:
        (self.dir / "notes.md").write_text(markdown, encoding="utf-8")
        if snapshot:
            (self.dir / "notes" / f"{turn:06d}.md").write_text(markdown, encoding="utf-8")

    def frame_path(self, turn: int, keep: bool) -> Path:
        return self.frames_dir / (f"{turn:06d}.png" if keep else "current.png")

    def close(self) -> None:
        for fh in (self._turns, self._events, self._summaries, self._metrics_fh):
            try:
                fh.close()
            except OSError:
                pass


def new_run_dir(runs_dir: Path, model: str, label: str = "") -> Path:
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    safe_model = "".join(c if c.isalnum() or c in "-._" else "-" for c in model)
    name = f"{stamp}_{safe_model}" + (f"_{label}" if label else "")
    path = Path(runs_dir) / name
    path.mkdir(parents=True, exist_ok=False)
    return path


INDEX_FIELDS = ["run_id", "started", "ended", "model", "prompt", "mode", "turns", "cost_usd",
                "best_milestone", "badges", "stop_reason"]


def append_index(runs_dir: Path, row: dict) -> None:
    path = Path(runs_dir) / "index.csv"
    new = not path.exists()
    with open(path, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=INDEX_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)
