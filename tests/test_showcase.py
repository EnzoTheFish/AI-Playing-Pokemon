import shutil

import pytest

from agent import showcase
from agent.config import load_config
from agent.llm import MockLLM
from agent.loop import Agent
from agent.mock_emulator import MockEmulator


@pytest.fixture
def mock_run(tmp_path):
    cfg = load_config(overrides={"emulator": {"mode": "mock"}, "llm": {"provider": "mock"},
                                 "budget": {"max_turns": 25},
                                 "run": {"runs_dir": str(tmp_path)}})
    run_dir = tmp_path / "r1"
    Agent(cfg, MockEmulator(), MockLLM(cfg), run_dir, say=lambda *a: None).run()
    return run_dir


def test_turns_record_video_position(mock_run):
    run = showcase.Run.load(mock_run)
    parts = {t["video"]["part"] for t in run.turns}
    assert len(parts) == 1
    seqs = [t["video"]["seq"] for t in run.turns]
    assert seqs == sorted(seqs) and seqs[-1] > 0
    frames = list(showcase.video_frames(run, 5, 10, 1.0, 30))
    assert frames and {t["turn"] for _, t in frames} <= set(range(5, 11))


def test_questions_and_highlights():
    turns = [{"turn": 1, "reason": "Vou apertar A.", "speech": "", "reasoning": ""},
             {"turn": 2, "reason": "Será que esse menino é o rival? Vou falar com ele.", "speech": ""},
             {"turn": 3, "reasoning": "Onde fica a saída desta casa? Talvez na escada.", "reason": "descer"}]
    qs = showcase.questions(turns)
    assert [n for n, _ in qs] == [2, 3]
    assert qs[0][1].endswith("rival?")


def test_build_showcase(mock_run, tmp_path):
    out = tmp_path / "show"
    res = showcase.build_showcase(mock_run, out, since=1, video=shutil.which("ffmpeg") is not None,
                                  llm=None, asset_base="https://exemplo/rel", say=lambda *a: None)
    md = (out / "destaques.md").read_text(encoding="utf-8")
    assert "## Momentos" in md and "https://exemplo/rel/mosaico.png" in md
    assert (out / "mosaico.png").exists()
    assert len(list(out.glob("t*.png"))) == res["highlights"] > 0
    if shutil.which("ffmpeg"):
        assert (out / "gameplay.mp4").stat().st_size > 10_000


def test_diary_uses_llm(mock_run, tmp_path):
    cfg = load_config(overrides={"llm": {"provider": "mock"}})
    out = tmp_path / "show2"
    showcase.build_showcase(mock_run, out, video=False, llm=MockLLM(cfg), say=lambda *a: None)
    assert (out / "destaques.md").read_text(encoding="utf-8").startswith("Resumo (mock)")
