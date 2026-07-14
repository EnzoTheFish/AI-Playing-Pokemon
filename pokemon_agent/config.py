"""Configuracao sem dependencias externas, incluindo leitura simples de .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


@dataclass(frozen=True, slots=True)
class Settings:
    root: Path
    ipc_dir: Path
    agent: str
    api_key: str
    api_url: str
    model: str
    decision_interval: float
    state_timeout: float

    @classmethod
    def load(cls, agent_override: str | None = None) -> "Settings":
        _load_dotenv(ROOT / ".env")
        agent = (agent_override or os.getenv("AGENT_PROVIDER", "auto")).lower()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if agent == "auto":
            agent = "openai" if openai_key else "deepseek" if deepseek_key else "rule"
        if agent == "openai" and not openai_key:
            raise ValueError(
                "OPENAI_API_KEY nao foi definida. Copie .env.example para .env e adicione a chave."
            )
        if agent == "deepseek" and not deepseek_key:
            raise ValueError(
                "DEEPSEEK_API_KEY nao foi definida. Copie .env.example para .env e adicione a chave."
            )

        if agent == "deepseek":
            api_key = deepseek_key
            api_url = os.getenv(
                "DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions"
            ).strip()
            model = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash").strip()
        else:
            api_key = openai_key
            api_url = os.getenv(
                "OPENAI_API_URL", "https://api.openai.com/v1/responses"
            ).strip()
            model = os.getenv("OPENAI_MODEL", "gpt-5-mini").strip()

        return cls(
            root=ROOT,
            ipc_dir=ROOT / "ipc",
            agent=agent,
            api_key=api_key,
            api_url=api_url,
            model=model,
            decision_interval=max(0.2, float(os.getenv("DECISION_INTERVAL", "1.0"))),
            state_timeout=max(5.0, float(os.getenv("STATE_TIMEOUT", "120"))),
        )
