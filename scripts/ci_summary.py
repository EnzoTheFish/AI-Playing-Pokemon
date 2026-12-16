"""Resumo da última execução em Markdown (para o GitHub Actions e para ler no celular).

Uso: python scripts/ci_summary.py runs [pasta-da-execucao]
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


def latest_run(runs: Path) -> Path | None:
    dirs = [d for d in runs.iterdir() if d.is_dir() and (d / "config.json").exists()]
    return max(dirs, key=lambda d: d.name) if dirs else None


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def short(text: str | None, n: int = 160) -> str:
    text = " ".join((text or "").split()).replace("|", "/")
    return text if len(text) <= n else text[: n - 1] + "…"


def summary(runs: Path, run: Path | None = None) -> str:
    run = run or latest_run(runs)
    if run is None:
        return "Nenhuma execução encontrada.\n"
    turns = read_jsonl(run / "turns.jsonl")
    events = read_jsonl(run / "events.jsonl")
    end = next((e for e in reversed(events) if e.get("event") in ("fim", "parada", "erro_fatal")), {})
    milestones = [e.get("marco") for e in events if e.get("event") == "marco"]
    maps = [e.get("mapa") or e.get("map") for e in events if e.get("event") == "mapa_novo"]
    last = turns[-1] if turns else {}
    ram = last.get("ram") or {}
    lines = [
        f"## {run.name}",
        "",
        f"- **Turnos:** {last.get('turn', 0)}",
        f"- **Gasto:** US$ {float(last.get('cost_total_usd') or 0):.4f}",
        f"- **Motivo da parada:** {end.get('motivo') or end.get('erro') or 'ainda rodando'}",
        f"- **Objetivo atual:** {short(last.get('goal'))}",
        f"- **Onde está:** {ram.get('map', 'tela sem mapa (menu ou abertura)')}"
        + (f", x={ram.get('x')} y={ram.get('y')}" if ram.get("ready") else ""),
        f"- **Marcos:** {', '.join(m for m in milestones if m) or 'nenhum ainda'}",
        f"- **Mapas visitados:** {len(maps)}",
    ]
    errors = [t for t in turns if t.get("error")]
    if errors:
        lines.append(f"- **Turnos com aviso de erro:** {len(errors)} (último: {short(errors[-1]['error'], 120)})")
    lines += ["", "### Últimos turnos", "", "| Turno | Botões | Motivo |", "|---|---|---|"]
    for t in turns[-12:]:
        lines.append(f"| {t.get('turn')} | {' '.join(t.get('executed') or []) or '-'} | {short(t.get('reason'))} |")
    notes = run / "notes.md"
    if notes.exists() and notes.read_text(encoding="utf-8").strip():
        lines += ["", "### Anotações do agente", "", notes.read_text(encoding="utf-8")[:3000]]
    index = runs / "index.csv"
    if index.exists():
        rows = list(csv.DictReader(index.open(encoding="utf-8")))[-5:]
        if rows:
            lines += ["", "### Últimas sessões (runs/index.csv)", "",
                      "| Execução | Turnos | Gasto US$ | Melhor marco | Parada |", "|---|---|---|---|---|"]
            for r in rows:
                lines.append(f"| {r['run_id']} | {r['turns']} | {r['cost_usd']} | "
                             f"{r['best_milestone'] or '-'} | {short(r['stop_reason'], 60)} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    runs_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "runs")
    run_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    print(summary(runs_dir, run_dir))
