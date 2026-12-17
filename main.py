"""Linha de comando do agente que joga Pokémon.

Exemplos:
    python main.py --mock --max-turns 30          # tudo falso: sem ROM, sem chave, sem custo
    python main.py --smoke                        # testa a ponte com o mGBA (sem LLM)
    python main.py --llm mock --max-turns 50      # mGBA de verdade + LLM falsa (sem custo)
    python main.py                                # execução nova com o config.toml
    python main.py --max-turns 500 --max-cost 1   # muda os tetos só desta vez
    python main.py --resume runs/2026-12-16_153000_gemini-3.1-flash-lite
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent.config import load_config, load_dotenv, resolve
from agent.emulator import open_emulator
from agent.llm import LLMError, make_llm
from agent.logger import new_run_dir
from agent.loop import Agent


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Agente de LLM que joga Pokémon FireRed no mGBA.")
    p.add_argument("--config", default=None, help="arquivo de configuração (padrão: config.toml)")
    p.add_argument("--mock", action="store_true", help="emulador e LLM falsos (teste sem custo)")
    p.add_argument("--smoke", action="store_true", help="só testa a ponte com o mGBA, sem LLM")
    p.add_argument("--resume", metavar="PASTA", help="retoma uma execução de runs/")
    p.add_argument("--llm", choices=["gemini", "mock"], help="provedor da LLM (mock = falsa, sem custo)")
    p.add_argument("--model", help="modelo do Gemini (sobrescreve o config)")
    p.add_argument("--max-turns", type=int, help="teto de turnos (total da execução)")
    p.add_argument("--max-cost", type=float, help="teto de gasto em US$ da execução")
    p.add_argument("--mode", choices=["puro", "assistido"], help="o que o agente recebe no prompt")
    p.add_argument("--emulator", choices=["headless", "gui", "attach", "mock"], help="como abrir o mGBA")
    p.add_argument("--more-turns", type=int, help="ao retomar: roda mais N turnos a partir de onde parou")
    p.add_argument("--more-cost", type=float, help="ao retomar: pode gastar mais US$ X nesta sessão")
    p.add_argument("--max-minutes", type=float, help="para com checkpoint depois de N minutos")
    p.add_argument("--label", default="", help="texto extra no nome da pasta da execução")
    return p.parse_args(argv)


def build_overrides(args) -> dict:
    o: dict = {}
    if args.mock:
        o.setdefault("emulator", {})["mode"] = "mock"
        o.setdefault("llm", {})["provider"] = "mock"
    if args.llm:
        o.setdefault("llm", {})["provider"] = args.llm
    if args.emulator:
        o.setdefault("emulator", {})["mode"] = args.emulator
    if args.model:
        o.setdefault("llm", {})["model"] = args.model
    if args.max_turns is not None:
        o.setdefault("budget", {})["max_turns"] = args.max_turns
    if args.max_cost is not None:
        o.setdefault("budget", {})["max_cost_usd"] = args.max_cost
    if args.mode:
        o.setdefault("agent", {})["mode"] = args.mode
    if args.max_minutes is not None:
        o.setdefault("budget", {})["max_minutes"] = args.max_minutes
    return o


def resume_config(args, resume_dir: Path) -> dict:
    """Config de uma execução retomada: o que a define vem dela, o resto do config atual."""
    from agent.config import deep_merge
    saved = json.loads((resume_dir / "config.json").read_text(encoding="utf-8"))["config"]
    cfg = load_config(args.config)
    # Preço, espera e limites vêm sempre do config atual: podem ter mudado, e o modelo também.
    current = {k: cfg["llm"][k] for k in ("prices", "timeout_s", "max_retries", "max_requests_per_minute")
               if k in cfg["llm"]}
    # Mantém o que define a execução (modelo, prompt, modo); o resto vem do config atual.
    for section in ("llm", "agent"):
        cfg[section].update(saved.get(section, {}))
    for key in ("price_input_per_m", "price_output_per_m"):
        cfg["llm"].pop(key, None)
    cfg["llm"].update(current)
    if saved.get("emulator", {}).get("mode") == "mock":
        cfg["emulator"]["mode"] = "mock"  # o savestate falso só funciona no emulador falso
    return deep_merge(cfg, build_overrides(args))


def smoke(cfg: dict) -> int:
    """Fase 2: anda 10 passos, tira um print, salva e carrega um savestate."""
    from agent import ram
    out = resolve(cfg, cfg["run"]["runs_dir"]) / "smoke"
    out.mkdir(parents=True, exist_ok=True)
    emu, proc = open_emulator(cfg, log_path=out / "mgba.log")
    try:
        print("Emulador:", emu.info())
        emu.wait(60)
        emu.screenshot(out / "antes.png")
        state_path = emu.save_state(out / "smoke.ss0")
        before = ram.read_state(emu)
        for button in ["UP", "DOWN", "LEFT", "RIGHT", "UP", "DOWN", "LEFT", "RIGHT", "A", "B"]:
            emu.press([button])
        emu.screenshot(out / "depois.png")
        emu.load_state(state_path)
        emu.wait(1)
        emu.screenshot(out / "recarregado.png")
        after = ram.read_state(emu)
        print("RAM antes:", json.dumps(before, ensure_ascii=False))
        print("RAM depois de recarregar:", json.dumps(after, ensure_ascii=False))
        print(f"OK. Prints e savestate em {out}")
        return 0
    finally:
        emu.close()
        proc.stop()


def main(argv=None) -> int:
    args = parse_args(argv)
    load_dotenv()

    resume_dir = Path(args.resume).resolve() if args.resume else None
    cfg = resume_config(args, resume_dir) if resume_dir else load_config(args.config, build_overrides(args))

    if args.smoke:
        return smoke(cfg)

    try:
        llm = make_llm(cfg)
    except LLMError as err:
        print(err, file=sys.stderr)
        return 2

    runs_dir = resolve(cfg, cfg["run"]["runs_dir"])
    if resume_dir:
        run_dir = resume_dir
    else:
        model = cfg["llm"]["model"] if cfg["llm"]["provider"] != "mock" else "mock"
        run_dir = new_run_dir(runs_dir, model, args.label)

    emu, proc = open_emulator(cfg, log_path=run_dir / "mgba.log")
    try:
        agent = Agent(cfg, emu, llm, run_dir, resume=bool(resume_dir))
        # Tetos "a mais": contados a partir de onde a execução está agora.
        if args.more_turns is not None:
            agent.cfg["budget"]["max_turns"] = agent.state.turn + args.more_turns
        if args.more_cost is not None:
            agent.cfg["budget"]["max_cost_usd"] = agent.state.cost_usd + args.more_cost
        reason = agent.run()
    finally:
        emu.close()
        proc.stop()
    return 0 if not reason.startswith("erro") else 1


if __name__ == "__main__":
    sys.exit(main())
