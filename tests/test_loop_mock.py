import csv
import json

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
