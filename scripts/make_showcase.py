"""Gera o vídeo da gameplay, os destaques e o mosaico de uma execução.

Uso:
    python scripts/make_showcase.py runs/PASTA                 # tudo, sem LLM
    python scripts/make_showcase.py runs/PASTA --diario        # + diário escrito pelo Gemini
    python scripts/make_showcase.py runs/PASTA --desde 101 --ate 200 --rapido 2

Sai em runs/PASTA/showcase/turnos_A-B/: gameplay.mp4, mosaico.png, destaques.md
e os prints dos destaques (t000123.png). Precisa do ffmpeg para o vídeo.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.budget import SpendLedger  # noqa: E402
from agent.config import load_config, load_dotenv, resolve  # noqa: E402
from agent.llm import make_llm  # noqa: E402
from agent.showcase import Run, build_showcase  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("run", help="pasta da execução em runs/")
    p.add_argument("--desde", type=int, default=1, help="primeiro turno (padrão 1)")
    p.add_argument("--ate", type=int, default=None, help="último turno (padrão: o último)")
    p.add_argument("--saida", default=None, help="pasta de saída")
    p.add_argument("--sem-video", action="store_true", help="não gera o MP4")
    p.add_argument("--rapido", type=int, default=1, help="acelera o vídeo N vezes")
    p.add_argument("--diario", action="store_true", help="pede ao Gemini um diário da sessão (custa centavos)")
    p.add_argument("--momentos", type=int, default=12, help="quantos destaques escolher")
    p.add_argument("--url-base", default="", help="endereço onde as imagens vão ficar (para releases)")
    args = p.parse_args(argv)

    run_dir = Path(args.run).resolve()
    run = Run.load(run_dir)
    if not run.turns:
        print(f"Nenhum turno em {run_dir}.", file=sys.stderr)
        return 2
    until = args.ate or run.turns[-1]["turn"]
    out = Path(args.saida) if args.saida else run_dir / "showcase" / f"turnos_{args.desde}-{until}"

    llm, ledger = None, None
    if args.diario:
        load_dotenv()
        cfg = load_config()
        cfg["llm"].update({k: v for k, v in (run.config.get("config", {}).get("llm") or {}).items()
                           if k in ("provider", "model")})
        cfg["llm"]["model"] = run.model if run.model not in ("?", "mock") else cfg["llm"]["model"]
        try:
            llm = make_llm(cfg)
            ledger = SpendLedger(resolve(cfg, cfg["run"]["runs_dir"]))
        except Exception as err:  # noqa: BLE001
            print(f"Sem diário: {err}", file=sys.stderr)

    result = build_showcase(run_dir, out, since=args.desde, until=until, video=not args.sem_video,
                            speed=max(1, args.rapido), llm=llm, asset_base=args.url_base,
                            k=args.momentos)
    if ledger and result["cost_usd"]:
        ledger.add(result["cost_usd"])
        print(f"Diário: US$ {result['cost_usd']:.4f}")
    print(f"Pronto: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
