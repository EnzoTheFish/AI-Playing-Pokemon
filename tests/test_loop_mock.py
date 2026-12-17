import csv
import json

from PIL import Image

from agent.config import load_config
from agent.llm import MockLLM, QuotaExhausted
from agent.logger import new_run_dir
from agent.loop import Agent
from agent.mock_emulator import MockEmulator


def make_cfg(tmp_path, **budget):
    return load_config(overrides={
        "emulator": {"mode": "mock", "settle_frames": 0},
        "llm": {"provider": "mock"},
        "budget": {"max_turns": 30, "max_cost_usd": 1.0, **budget},
        "run": {"runs_dir": str(tmp_path / "runs"), "checkpoint_every": 10},
        "agent": {"summary_every": 10},
    })


def run_agent(cfg, run_dir, llm=None, emu=None, resume=False):
    agent = Agent(cfg, emu or MockEmulator(), llm or MockLLM(cfg), run_dir, say=lambda *a: None, resume=resume)
    return agent, agent.run()


def test_full_run_writes_everything(tmp_path):
    cfg = make_cfg(tmp_path)
    run_dir = new_run_dir(tmp_path / "runs", "mock")
    agent, reason = run_agent(cfg, run_dir)
    assert reason.startswith("teto de turnos")
    turns = [json.loads(l) for l in (run_dir / "turns.jsonl").read_text().splitlines()]
    assert [t["turn"] for t in turns] == list(range(1, 31))
    first = turns[0]
    for key in ("reasoning", "tool_calls", "executed", "ram", "cost_usd", "screen_hash", "frame"):
        assert key in first
    assert (run_dir / "frames" / "000030.png").exists()
    assert (run_dir / "notes.md").read_text().startswith("# Objetivo atual")
    assert len((run_dir / "summaries.jsonl").read_text().splitlines()) == 3
    events = [json.loads(l)["event"] for l in (run_dir / "events.jsonl").read_text().splitlines()]
    assert "marco" in events and "checkpoint" in events and events[-1] == "fim"
    rows = list(csv.DictReader(open(run_dir / "metrics.csv")))
    assert len(rows) == 30 and int(rows[-1]["maps_visited"]) >= 4
    index = list(csv.DictReader(open(tmp_path / "runs" / "index.csv")))
    assert index[-1]["turns"] == "30" and index[-1]["best_milestone"]
    # o modo mock não suja o controle de gasto real
    assert not (tmp_path / "runs" / "spend.json").exists()


def test_resume_continues(tmp_path):
    cfg = make_cfg(tmp_path)
    run_dir = new_run_dir(tmp_path / "runs", "mock")
    emu1 = MockEmulator()
    run_agent(cfg, run_dir, emu=emu1)
    cfg["budget"]["max_turns"] = 45
    emu2 = MockEmulator()
    agent, reason = run_agent(cfg, run_dir, emu=emu2, resume=True)
    turns = [json.loads(l)["turn"] for l in (run_dir / "turns.jsonl").read_text().splitlines()]
    assert turns == list(range(1, 46))
    assert agent.state.cost_usd > 0


def test_run_budget_stops(tmp_path):
    cfg = make_cfg(tmp_path, max_cost_usd=0.002)
    run_dir = new_run_dir(tmp_path / "runs", "mock")
    agent, reason = run_agent(cfg, run_dir)
    assert "teto de gasto da execução" in reason
    assert agent.state.cost_usd <= 0.002
    assert agent.state.turn < 30


def test_monthly_cap_stops(tmp_path):
    cfg = make_cfg(tmp_path, monthly_cap_usd=0.0015)
    cfg["llm"]["provider"] = "gemini"  # ledger real em runs/spend.json
    run_dir = new_run_dir(tmp_path / "runs", "x")
    agent, reason = run_agent(cfg, run_dir, llm=MockLLM(cfg))
    assert "mês" in reason
    spent = json.loads((tmp_path / "runs" / "spend.json").read_text())
    assert sum(spent.values()) <= 0.0015


def test_quota_stops_with_checkpoint(tmp_path):
    cfg = make_cfg(tmp_path)

    class QuotaAfter5(MockLLM):
        def decide(self, *a):
            if self.calls >= 5:
                raise QuotaExhausted("acabou")
            return super().decide(*a)

    run_dir = new_run_dir(tmp_path / "runs", "mock")
    agent, reason = run_agent(cfg, run_dir, llm=QuotaAfter5(cfg))
    assert "cota" in reason and agent.state.turn == 5
    latest = json.loads((run_dir / "checkpoints" / "latest.json").read_text())
    assert latest["turn"] == 5


def test_stuck_warning_reaches_prompt(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["budget"]["max_turns"] = 12
    cfg["agent"]["still_turns"] = 0  # só o aviso antigo (mesma tela N vezes)
    cfg["agent"]["circle_max_screens"] = 0
    prompts = []

    class Spy(MockLLM):
        def decide(self, system, text, image):
            prompts.append(text)
            return super().decide(system, text, image)

    run_dir = new_run_dir(tmp_path / "runs", "mock")
    run_agent(cfg, run_dir, llm=Spy(cfg, stuck=True))
    assert any("preso" in p for p in prompts[8:])


def test_motion_warning_when_screen_does_not_change(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg["budget"]["max_turns"] = 8
    prompts = []

    class Spy(MockLLM):
        def decide(self, system, text, image):
            prompts.append(text)
            return super().decide(system, text, image)

    run_dir = new_run_dir(tmp_path / "runs", "mock")
    run_agent(cfg, run_dir, llm=Spy(cfg, stuck=True))
    assert not any("não mudaram a tela" in p for p in prompts[:3])
    assert any("não mudaram a tela" in p and "o que já tentei" in p for p in prompts[4:])
    turns = [json.loads(line) for line in (run_dir / "turns.jsonl").read_text().splitlines()]
    assert any(t.get("motion_warning") for t in turns)


class TalkEmulator(MockEmulator):
    """Emulador falso com uma conversa de 3 falas que recomeça com um A a mais."""

    LINES = 3

    def __init__(self):
        super().__init__()
        self.line = 0  # 0 = sem caixa; 1..LINES = fala aberta
        self.opened = 0

    def press(self, buttons, hold_frames=None, wait_frames=None) -> int:
        for b in buttons:
            if b == "A":
                if self.line == 0:
                    self.opened += 1
                self.line = 0 if self.line == self.LINES else self.line + 1
            self.frame += 32
        return self.frame

    def screenshot(self, path):
        from PIL import ImageDraw
        path = super().screenshot(path)
        if self.line:
            img = Image.open(path).convert("RGB")
            d = ImageDraw.Draw(img)
            d.rectangle([2, 112, 237, 157], fill=(255, 255, 255))
            d.text((10, 120), f"fala {self.line}", fill=(200, 40, 40))
            img.save(path)
        return path


class FiveA(MockLLM):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.prompts = []

    def decide(self, system, text, image_png):
        self.prompts.append(text)
        self.calls += 1
        return self._result([{"name": "press_buttons", "args": {"buttons": ["A"] * 5, "reason": "falar"}}],
                            text, image_png)


def test_presses_stop_when_text_box_closes(tmp_path):
    cfg = make_cfg(tmp_path, max_turns=2)
    run_dir = new_run_dir(tmp_path / "runs", "mock")
    emu = TalkEmulator()
    emu.line = 1  # começa no meio da conversa, como nas rodadas 16 e 17
    llm = FiveA(cfg)
    run_agent(cfg, run_dir, llm=llm, emu=emu)
    # 1ª jogada: fala 1 -> 2 -> 3 -> fecha; parou ali, sem reabrir
    events = [json.loads(l) for l in (run_dir / "events.jsonl").read_text().splitlines()]
    cut = [e for e in events if e["event"] == "teclas_cortadas"]
    assert cut[0]["turn"] == 1 and cut[0]["apertadas"] == ["A"] * 3 and cut[0]["puladas"] == ["A"] * 2
    assert "a caixa de texto fechou depois de [A A A]" in llm.prompts[1]
    assert "[A A A] falar" in llm.prompts[1]


def test_presses_not_cut_when_disabled(tmp_path):
    cfg = make_cfg(tmp_path, max_turns=1)
    cfg["agent"]["text_box_min"] = 0
    run_dir = new_run_dir(tmp_path / "runs", "mock")
    emu = TalkEmulator()
    emu.line = 1
    run_agent(cfg, run_dir, llm=FiveA(cfg), emu=emu)
    # o 3º A fechou a conversa, o 4º reabriu e o 5º já foi para a 2ª fala
    assert emu.opened == 1 and emu.line == 2


def test_grid_note_reaches_prompt_only_when_on(tmp_path):
    for grid in (True, False):
        cfg = make_cfg(tmp_path / f"g{grid}", max_turns=1)
        cfg["agent"]["grid"] = grid
        run_dir = new_run_dir(tmp_path / f"g{grid}" / "runs", "mock")
        llm = FiveA(cfg)
        run_agent(cfg, run_dir, llm=llm)
        assert ("cada quadrado é um passo" in llm.prompts[0]) is grid


def test_resume_with_other_model_records_it(tmp_path):
    import copy
    cfg = make_cfg(tmp_path, max_turns=10)
    cfg["llm"].update({"provider": "gemini", "model": "gemini-3.1-flash-lite"})
    run_dir = new_run_dir(tmp_path / "runs", "gemini-3.1-flash-lite")
    emu = MockEmulator()
    run_agent(cfg, run_dir, llm=MockLLM(cfg), emu=emu)
    cfg2 = copy.deepcopy(cfg)
    cfg2["llm"]["model"] = "gemini-3.8-flash"
    cfg2["budget"]["max_turns"] = 15
    run_agent(cfg2, run_dir, llm=MockLLM(cfg2), emu=emu, resume=True)
    info = json.loads((run_dir / "config.json").read_text())
    assert info["model"] == "gemini-3.8-flash"
    assert info["config"]["llm"]["model"] == "gemini-3.8-flash"
    assert info["models"] == [{"from_turn": 1, "model": "gemini-3.1-flash-lite"},
                              {"from_turn": 11, "model": "gemini-3.8-flash"}]
