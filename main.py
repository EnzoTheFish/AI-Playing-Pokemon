"""Ponto de entrada do jogador autonomo de Pokemon FireRed."""

from __future__ import annotations

import argparse
import sys

from pokemon_agent.config import Settings
from pokemon_agent.runner import GameRunner


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inicia o mGBA e executa um agente que joga Pokemon sozinho."
    )
    parser.add_argument(
        "--agent",
        choices=("auto", "rule", "openai", "deepseek"),
        default="auto",
        help=(
            "Escolhe o provedor. auto prefere OpenAI, depois DeepSeek e por fim "
            "o agente local."
        ),
    )
    parser.add_argument(
        "--no-launch",
        action="store_true",
        help="Nao abre outro mGBA (util quando o emulador ja esta aberto).",
    )
    parser.add_argument(
        "--once", action="store_true", help="Executa somente uma decisao e encerra."
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        settings = Settings.load(agent_override=args.agent)
        runner = GameRunner(settings)
        runner.run(launch_emulator=not args.no_launch, once=args.once)
    except KeyboardInterrupt:
        print("\nAgente encerrado pelo usuario.")
    except Exception as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
