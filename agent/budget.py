"""Tetos de gasto: por execução e por mês (somando todas as execuções)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


class SpendLedger:
    """Guarda em runs/spend.json quanto já foi gasto em cada mês."""

    def __init__(self, runs_dir: Path):
        self.path = Path(runs_dir) / "spend.json"

    @staticmethod
    def month() -> str:
        return time.strftime("%Y-%m")

    def _read(self) -> dict:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                return {}
        return {}

    def spent_this_month(self) -> float:
        return float(self._read().get(self.month(), 0.0))

    def add(self, usd: float) -> float:
        if usd <= 0:
            return self.spent_this_month()
        data = self._read()
        m = self.month()
        data[m] = round(float(data.get(m, 0.0)) + usd, 6)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
        return data[m]


def budget_stop_reason(cfg: dict, run_cost: float, next_call_estimate: float,
                       ledger: SpendLedger) -> str | None:
    """Devolve o motivo para parar antes da próxima chamada, ou None."""
    b = cfg["budget"]
    max_run = float(b.get("max_cost_usd") or 0)
    if max_run > 0 and run_cost + next_call_estimate > max_run:
        return f"teto de gasto da execução (US$ {max_run:.2f})"
    cap = float(b.get("monthly_cap_usd") or 0)
    if cap > 0 and ledger.spent_this_month() + next_call_estimate > cap:
        return f"teto de gasto do mês (US$ {cap:.2f})"
    return None
