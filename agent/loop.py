"""O ciclo de cada turno: print -> RAM (só log) -> LLM -> log -> botões."""

from __future__ import annotations

import hashlib
import io
import json
import signal
import subprocess
import time
from pathlib import Path

from PIL import Image

from . import ram as ramlib
from . import screen as screenlib
from .budget import SpendLedger, budget_stop_reason
from .checkpoint import latest_checkpoint, load_checkpoint, save_checkpoint
from .config import ROOT, resolve
from .llm import LLMError, QuotaExhausted
from .logger import RunLogger, append_index, now_iso
from .memory import SUMMARY_SYSTEM, AgentState, Memory
from .metrics import MetricsTracker
from .tools import parse_calls

MAX_CONSECUTIVE_ERRORS = 3
TEXT_SETTLE_STEP = 8  # frames entre um print e outro enquanto o texto aparece


def prompt_version(path: Path) -> str:
    data = path.read_bytes()
    return f"{path.stem}@{hashlib.sha1(data).hexdigest()[:8]}"


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def prepare_image(png_path: Path, scale: int, grid: bool = False) -> tuple[bytes, str]:
    """Devolve (PNG ampliado para a LLM, hash da tela original).

    Com grid, a imagem da LLM ganha a grade de quadrados; o print salvo e o vídeo
    continuam sem ela.
    """
    with Image.open(png_path) as im:
        rgb = im.convert("RGB")
    digest = hashlib.sha1(rgb.tobytes()).hexdigest()[:16]
    if scale and scale > 1:
        rgb = rgb.resize((rgb.width * scale, rgb.height * scale), Image.NEAREST)
    if grid:
        rgb = screenlib.draw_grid(rgb, scale or 1)
    buf = io.BytesIO()
    rgb.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), digest


class Agent:
    def __init__(self, cfg: dict, emu, llm, run_dir: Path, say=print, resume: bool = False):
        self.cfg = cfg
        self.emu = emu
        self.llm = llm
        self._cut_note: str | None = None
        self.run_dir = Path(run_dir)
        self.say = say
        self.log = RunLogger(self.run_dir)
        acfg = cfg["agent"]
        self.prompt_path = resolve(cfg, acfg["prompt"])
        self.system_prompt = self.prompt_path.read_text(encoding="utf-8")
        runs_dir = resolve(cfg, cfg["run"]["runs_dir"])
        self.runs_dir = runs_dir
        is_mock = cfg["llm"]["provider"] == "mock"
        self.ledger = SpendLedger(self.run_dir if is_mock else runs_dir)
        self.stop_reason = ""
        self._interrupted = False

        state = AgentState()
        if resume:
            ck = latest_checkpoint(self.run_dir)
            if not ck:
                raise FileNotFoundError(f"nenhum checkpoint em {self.run_dir / 'checkpoints'}")
            state = AgentState.from_dict(load_checkpoint(ck, emu))
            self.log.event("retomada", state.turn, checkpoint=ck.name)
            self._note_model_change(state.turn)
            self.say(f"Retomando {self.run_dir.name} do turno {state.turn} ({ck.name}).")
        else:
            start = cfg["emulator"].get("start_savestate")
            if start:
                emu.load_state(resolve(cfg, start))
            self._write_run_config()
        self.state = state
        self.memory = Memory(state, acfg["history_turns"], acfg["summary_every"],
                             acfg["loop_repeat_threshold"], acfg["loop_window"])
        self.metrics = MetricsTracker(state.metrics)
        self._last_hash = state.screen_hashes[-1] if state.screen_hashes else None
        self._thumbs: list = []  # miniaturas das últimas telas (não vão para o checkpoint)
        self.video_part = self._start_recording()

    # -- a jogada anterior mudou a tela? ------------------------------------
    def _observe_motion(self, frame_path: Path, screen_hash: str) -> float | None:
        """Compara a tela atual com a do turno anterior e marca o resultado no histórico."""
        s, acfg = self.state, self.cfg["agent"]
        try:
            thumb = screenlib.thumbnail(frame_path)
        except Exception:  # noqa: BLE001
            thumb = None
        change = None
        if thumb is not None and self._thumbs:
            change = round(screenlib.change_fraction(self._thumbs[-1], thumb), 4)
        if s.history:
            if change is not None:
                s.history[-1]["screen_changed"] = change >= float(acfg.get("change_threshold", 0.005))
                s.history[-1]["screen_change"] = change
            else:  # primeiro turno depois de retomar: só dá para comparar o hash
                s.history[-1]["screen_changed"] = screen_hash != self._last_hash
        if thumb is not None:
            self._thumbs.append(thumb)
            self._thumbs = self._thumbs[-(int(acfg.get("circle_window", 12)) + 1):]
        return change

    def _circling(self) -> tuple[int, int] | None:
        """(jogadas, telas) quando as últimas jogadas só alternaram entre poucas telas."""
        acfg = self.cfg["agent"]
        window, max_screens = int(acfg.get("circle_window", 12)), int(acfg.get("circle_max_screens", 0))
        if window <= 0 or max_screens <= 0 or len(self._thumbs) < window + 1:
            return None
        if len(self.state.history) < window:
            return None
        screens = screenlib.count_distinct(self._thumbs, float(acfg.get("change_threshold", 0.005)))
        return (window, screens) if screens <= max_screens else None

    # -- gravação da gameplay ---------------------------------------------
    def _start_recording(self) -> str | None:
        """Cada vez que o emulador abre (início ou retomada) é uma parte nova."""
        rcfg = self.cfg["run"]
        if not rcfg.get("record_video") or not hasattr(self.emu, "record_start"):
            return None
        video_dir = self.run_dir / "video"
        part = time.strftime("part_%Y%m%d_%H%M%S")
        try:
            self.emu.record_start(video_dir / part, int(rcfg.get("record_every_frames", 2)))
        except Exception as err:  # noqa: BLE001 - gravar é opcional, jogar não
            self.log.event("gravacao_falhou", self.state.turn, erro=str(err))
            return None
        return part

    def _video_pos(self) -> dict | None:
        if not self.video_part:
            return None
        try:
            return {"part": self.video_part, "seq": self.emu.record_pos()}
        except Exception:  # noqa: BLE001
            return None

    # -- configuração gravada ---------------------------------------------
    def _note_model_change(self, turn: int) -> None:
        """Ao retomar com outro modelo, grava o novo no config.json da execução."""
        cfg_path = self.run_dir / "config.json"
        if self.cfg["llm"]["provider"] == "mock" or not cfg_path.exists():
            return
        info = json.loads(cfg_path.read_text(encoding="utf-8"))
        new = self.cfg["llm"]["model"]
        old = info.get("model", "")
        if new == old:
            return
        history = info.setdefault("models", [{"from_turn": 1, "model": old}])
        history.append({"from_turn": turn + 1, "model": new})
        info["model"] = new
        info.setdefault("config", {}).setdefault("llm", {})["model"] = new
        cfg_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        self.log.event("modelo_trocado", turn, antes=old, depois=new)
        self.say(f"Modelo trocado: {old} -> {new} a partir do turno {turn + 1}.")

    def _write_run_config(self) -> None:
        snapshot = {k: v for k, v in self.cfg.items() if not k.startswith("_")}
        info = {
            "created": now_iso(),
            "model": self.cfg["llm"]["model"] if self.cfg["llm"]["provider"] != "mock" else "mock",
            "provider": self.cfg["llm"]["provider"],
            "prompt_version": prompt_version(self.prompt_path),
            "commit": git_commit(),
            "emulator": self.emu.info() if hasattr(self.emu, "info") else "",
            "config": snapshot,
        }
        (self.run_dir / "config.json").write_text(json.dumps(info, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")

    # -- execução -----------------------------------------------------------
    def run(self) -> str:
        old_handler = signal.getsignal(signal.SIGINT)

        def on_sigint(signum, frame):
            if self._interrupted:
                raise KeyboardInterrupt
            self._interrupted = True
            self.say("Ctrl+C recebido: termino este turno, salvo o checkpoint e paro.")

        try:
            signal.signal(signal.SIGINT, on_sigint)
            signal.signal(signal.SIGTERM, on_sigint)  # GitHub Actions cancela com SIGTERM
        except ValueError:
            old_handler = None  # fora da thread principal (testes)
        try:
            max_turns = int(self.cfg["budget"]["max_turns"])
            max_minutes = float(self.cfg["budget"].get("max_minutes") or 0)
            deadline = time.monotonic() + max_minutes * 60 if max_minutes > 0 else None
            while not self.stop_reason:
                if deadline is not None and time.monotonic() >= deadline:
                    self.stop_reason = f"teto de tempo ({max_minutes:g} min)"
                    break
                if self._interrupted:
                    self.stop_reason = "interrompido pelo usuário"
                    break
                if self.state.turn >= max_turns:
                    self.stop_reason = f"teto de turnos ({max_turns})"
                    break
                self.step()
        except KeyboardInterrupt:
            self.stop_reason = "interrompido pelo usuário"
        except Exception as err:  # noqa: BLE001 - registra qualquer falha antes de sair
            self.stop_reason = f"erro: {err}"
            self.log.event("erro_fatal", self.state.turn, erro=repr(err))
            raise
        finally:
            if old_handler is not None:
                signal.signal(signal.SIGINT, old_handler)
            self._finish()
        return self.stop_reason

    def step(self) -> None:
        s = self.state
        turn = s.turn + 1
        ecfg, acfg, lcfg = self.cfg["emulator"], self.cfg["agent"], self.cfg["llm"]

        # 1. Tela atual (video_start: de onde o vídeo deste turno começa)
        video_start = self._video_pos()
        if ecfg.get("settle_frames"):
            self.emu.wait(int(ecfg["settle_frames"]))
        frame_path = self.log.frame_path(turn, bool(self.cfg["run"]["save_frames"]))
        self.emu.screenshot(frame_path)
        self._settle_text(frame_path)
        image_png, screen_hash = prepare_image(frame_path, int(lcfg.get("image_scale", 2)),
                                               bool(acfg.get("grid")))
        change = self._observe_motion(frame_path, screen_hash)
        self._last_hash = screen_hash
        repeats = self.memory.observe_screen(screen_hash)
        motion = screenlib.motion_warning(s.history, int(acfg.get("still_turns", 0)),
                                          self._circling())

        # 2. RAM: só para logs e métricas
        try:
            ram = ramlib.read_state(self.emu)
        except Exception as err:  # noqa: BLE001
            ram = {"ready": False, "erro": str(err)}
        events = self.metrics.update(turn, ram)
        ts = now_iso()
        for ev in events:
            self.log.event(ev.pop("event"), turn, **ev)
        milestone_now = any("marco" in ev for ev in events)

        # 3. Teto de gasto antes de chamar a LLM
        reason = budget_stop_reason(self.cfg, s.cost_usd, s.last_call_cost, self.ledger)
        if reason:
            self.stop_reason = reason
            self.log.event("parada", s.turn, motivo=reason)
            return

        # 4. LLM
        ram_text = ramlib.describe_for_prompt(ram) if acfg["mode"] == "assistido" else None
        prompt = self.memory.render(turn, repeats, ram_text, motion, self._cut_note,
                                    screenlib.GRID_NOTE if acfg.get("grid") else None)
        try:
            result = self.llm.decide(self.system_prompt, prompt, image_png)
            s.consecutive_errors = 0
        except QuotaExhausted as err:
            self.log.event("cota_esgotada", s.turn, erro=str(err))
            if self.cfg["budget"].get("stop_on_quota", True):
                self.stop_reason = f"cota do provedor esgotada ({err})"
                return
            time.sleep(60)
            return
        except LLMError as err:
            s.consecutive_errors += 1
            self.log.event("erro_llm", turn, erro=str(err), seguidos=s.consecutive_errors)
            if s.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                self.stop_reason = f"{MAX_CONSECUTIVE_ERRORS} erros seguidos da LLM: {err}"
            return
        self._account(result.cost_usd, result.tokens_in, result.tokens_out + result.tokens_thoughts)

        # 5. Decisão validada
        decision = parse_calls(result.calls, int(acfg["max_buttons_per_turn"]))
        old_goal = s.goal
        problems = self.memory.apply(decision)
        executed = decision.buttons or ["WAIT"]
        s.feedback = decision.errors + problems if result.calls else [
            "a resposta não chamou nenhuma ferramenta; use press_buttons."]

        # 6. Log ANTES de apertar
        record = {
            "turn": turn, "ts": ts, "latency_ms": result.latency_ms, "model": result.model,
            "frame": frame_path.name if self.cfg["run"]["save_frames"] else None,
            "screen_hash": screen_hash, "screen_repeats": repeats,
            "screen_change": change, "motion_warning": motion,
            "reasoning": result.thoughts, "text": result.text,
            "reason": decision.reason, "speech": decision.speech,
            "tool_calls": decision.tool_calls, "executed": executed,
            "goal": s.goal, "ram": ram,
            "tokens_in": result.tokens_in, "tokens_out": result.tokens_out,
            "tokens_thoughts": result.tokens_thoughts,
            "cost_usd": round(result.cost_usd, 8), "cost_total_usd": round(s.cost_usd, 6),
            "finish_reason": result.finish_reason,
            "error": "; ".join(s.feedback) or None,
            "video": video_start,
        }
        self.log.turn(record)
        if decision.speech:
            self.say(f"[t{turn}] \"{decision.speech}\"")

        # 7. Botões
        self._cut_note = None
        if decision.buttons:
            done, skipped = self._press(decision.buttons, frame_path)
            if skipped:
                executed = done
                self._cut_note = screenlib.describe_cut(done, skipped)
                self.log.event("teclas_cortadas", turn, apertadas=done, puladas=skipped,
                               motivo="a caixa de texto fechou")
        else:
            self.emu.wait(int(ecfg["hold_frames"]) + int(ecfg["wait_frames"]))

        entry = {"turn": turn, "buttons": executed, "reason": decision.reason or result.text[:200]}
        if self._cut_note:
            entry["cut"] = skipped
        if s.goal != old_goal:
            entry["goal_changed"] = s.goal
        self.memory.record(entry)
        s.turn = turn
        s.metrics = self.metrics.to_dict()
        self.log.metrics(self.metrics.row(turn, ts, ram, s.cost_usd))

        snapshot_every = int(self.cfg["run"]["notes_snapshot_every"])
        self.log.notes(self.memory.notes_markdown(), turn,
                       snapshot=bool(snapshot_every) and turn % snapshot_every == 0)

        # 8. Resumo periódico
        if self.memory.summary_due():
            self._summarize(turn)

        # 9. Checkpoint
        every = int(self.cfg["run"]["checkpoint_every"])
        if milestone_now or (every and turn % every == 0):
            self._checkpoint("marco" if milestone_now else "periódico")
        if turn % 10 == 0 or milestone_now:
            best = self.metrics.best_milestone() or "-"
            self.say(f"turno {turn} | US$ {s.cost_usd:.4f} | mapas {len(self.metrics.maps)} | marco: {best}")

    def _text_box_min(self) -> float:
        return float(self.cfg["agent"].get("text_box_min", 0) or 0)

    def _settle_text(self, frame_path: Path) -> None:
        """Com uma caixa de texto aberta, espera o texto terminar de aparecer.

        As letras surgem aos poucos; num print no meio da frase o agente acha que
        a fala "está cortada" e continua apertando A. Enquanto o texto aparece,
        a parte branca da caixa diminui; quando ela para de mudar, a frase acabou
        (a setinha que pisca só sobe e desce e não muda essa conta).
        """
        max_frames = int(self.cfg["agent"].get("text_settle_max_frames", 0) or 0)
        if max_frames <= 0 or not screenlib.text_box_open(frame_path, self._text_box_min()):
            return
        before = screenlib.text_box_fraction(frame_path)
        waited = 0
        while waited < max_frames:
            self.emu.wait(TEXT_SETTLE_STEP)
            waited += TEXT_SETTLE_STEP
            self.emu.screenshot(frame_path)
            now = screenlib.text_box_fraction(frame_path)
            if abs(now - before) < 1e-6:
                return
            before = now

    def _press(self, buttons: list[str], frame_path: Path) -> tuple[list[str], list[str]]:
        """Aperta as teclas. Se uma caixa de texto fecha no meio, para ali.

        Devolve (apertadas, puladas). Um A a mais de frente para alguém começa a
        mesma conversa de novo, e como o agente só vê o print do fim da jogada,
        ele nunca percebe que a conversa terminou (rodadas 16 e 17).
        """
        min_box = self._text_box_min()
        if min_box <= 0 or len(buttons) < 2:
            self.emu.press(buttons)
            return list(buttons), []
        box_open = screenlib.text_box_open(frame_path, min_box)
        probe = self.run_dir / "tecla.png"
        try:
            for i, b in enumerate(buttons):
                self.emu.press([b])
                if b not in ("A", "B") or i == len(buttons) - 1:
                    continue
                self.emu.screenshot(probe)
                now_open = screenlib.text_box_open(probe, min_box)
                if box_open and not now_open:
                    return list(buttons[:i + 1]), list(buttons[i + 1:])
                box_open = now_open
        finally:
            probe.unlink(missing_ok=True)
        return list(buttons), []

    def _account(self, cost: float, tin: int, tout: int) -> None:
        s = self.state
        s.cost_usd += cost
        s.tokens_in += tin
        s.tokens_out += tout
        s.llm_calls += 1
        s.last_call_cost = max(s.last_call_cost * 0.8, cost)
        self.ledger.add(cost)

    def _summarize(self, turn: int) -> None:
        reason = budget_stop_reason(self.cfg, self.state.cost_usd, self.state.last_call_cost, self.ledger)
        if reason:
            return
        try:
            res = self.llm.summarize(SUMMARY_SYSTEM, self.memory.summary_request())
        except LLMError as err:
            self.log.event("erro_resumo", turn, erro=str(err))
            return
        self._account(res.cost_usd, res.tokens_in, res.tokens_out + res.tokens_thoughts)
        if res.text:
            self.memory.apply_summary(res.text)
            self.log.summary(turn, res.text, res.cost_usd)

    def _checkpoint(self, reason: str) -> None:
        s = self.state
        s.metrics = self.metrics.to_dict()
        ck = save_checkpoint(self.run_dir, self.emu, s.to_dict(), s.turn, reason)
        self.log.event("checkpoint", s.turn, dir=ck.name, motivo=reason)

    def _finish(self) -> None:
        s = self.state
        reason = self.stop_reason or "fim"
        try:
            if s.turn > 0:
                self._checkpoint("fim")
        except Exception as err:  # noqa: BLE001
            self.log.event("erro_checkpoint", s.turn, erro=repr(err))
        self.log.event("fim", s.turn, motivo=reason, custo_usd=round(s.cost_usd, 6))
        info = {}
        cfg_path = self.run_dir / "config.json"
        if cfg_path.exists():
            info = json.loads(cfg_path.read_text(encoding="utf-8"))
        append_index(self.runs_dir, {
            "run_id": self.run_dir.name, "started": info.get("created", ""), "ended": now_iso(),
            "model": info.get("model", ""), "prompt": info.get("prompt_version", ""),
            "mode": self.cfg["agent"]["mode"], "turns": s.turn, "cost_usd": round(s.cost_usd, 6),
            "best_milestone": self.metrics.best_milestone(), "badges": self.metrics.last_badges,
            "stop_reason": reason,
        })
        self.log.close()
        self.say(f"Parei no turno {s.turn}: {reason}. Gasto: US$ {s.cost_usd:.4f}. "
                 f"Logs em {self.run_dir}")
