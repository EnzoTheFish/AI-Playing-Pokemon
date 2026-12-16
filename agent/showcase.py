"""Material de demonstração de uma execução: vídeo, destaques e mosaico.

- Vídeo (MP4 720x720): a gameplay gravada pelo bridge, com um painel embaixo
  mostrando o turno, o que o agente disse e por que apertou cada botão.
- Destaques (Markdown): os momentos mais interessantes, as perguntas que o
  agente se fez e o que ele anotou, com prints. Opcionalmente um "diário"
  escrito pelo Gemini a partir desses dados.
- Mosaico (PNG): os prints dos destaques numa imagem só, bom para o celular.
"""

from __future__ import annotations

import bisect
import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 720, 720
GAME_H = 480
PANEL_H = H - GAME_H

BG = (18, 20, 28)
FG = (240, 240, 240)
DIM = (150, 156, 170)
ACCENT = (255, 204, 77)
SPEECH = (130, 210, 255)

EVENT_LABELS = {
    "mapa_novo": "Lugar novo",
    "marco": "Marco",
    "time_mudou": "Time mudou",
    "insignias": "Insígnia",
    "time_desmaiado": "Time desmaiou",
}


# -- leitura da execução -------------------------------------------------
def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


@dataclass
class Run:
    path: Path
    turns: list[dict]
    events: dict[int, list[dict]]
    config: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "Run":
        path = Path(path)
        turns = load_jsonl(path / "turns.jsonl")
        events: dict[int, list[dict]] = {}
        for ev in load_jsonl(path / "events.jsonl"):
            events.setdefault(int(ev.get("turn", 0)), []).append(ev)
        cfg = {}
        if (path / "config.json").exists():
            cfg = json.loads((path / "config.json").read_text(encoding="utf-8"))
        return cls(path, turns, events, cfg)

    def select(self, since: int = 1, until: int | None = None) -> list[dict]:
        return [t for t in self.turns
                if t["turn"] >= since and (until is None or t["turn"] <= until)]

    @property
    def model(self) -> str:
        return self.config.get("model", "?")

    def frame_png(self, turn: dict) -> Path | None:
        name = turn.get("frame")
        p = self.path / "frames" / name if name else None
        return p if p and p.exists() else None


def event_text(ev: dict) -> str:
    kind = ev.get("event", "")
    label = EVENT_LABELS.get(kind)
    if not label:
        return ""
    detail = ev.get("descricao") or ev.get("map") or ev.get("marco") or ""
    if kind == "insignias":
        detail = f"agora são {ev.get('para', '?')}"
    elif kind == "time_mudou":
        if not ev.get("para"):
            return ""
        detail = f"{ev['para']} Pokémon"
    return f"{label}: {detail}".strip(": ")


def interesting_events(run: Run, turn: int) -> list[str]:
    return [t for t in (event_text(e) for e in run.events.get(turn, [])) if t]


# -- texto ---------------------------------------------------------------
_FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu",
              "C:/Windows/Fonts", "/Library/Fonts", "/System/Library/Fonts/Supplemental"]
_FONT_FILES = {False: ["DejaVuSans.ttf", "arial.ttf", "Arial.ttf"],
               True: ["DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"]}
_font_cache: dict = {}


def font(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _font_cache:
        for d in _FONT_DIRS:
            for name in _FONT_FILES[bold]:
                p = Path(d) / name
                if p.exists():
                    _font_cache[key] = ImageFont.truetype(str(p), size)
                    break
            if key in _font_cache:
                break
        else:
            _font_cache[key] = ImageFont.load_default(size=size)
    return _font_cache[key]


def clean(text: str | None) -> str:
    return " ".join((text or "").split())


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt, width: int, max_lines: int) -> list[str]:
    words, lines, cur = clean(text).split(" "), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=fnt) <= width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
        cur = w
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    used = " ".join(lines)
    if len(used) < len(clean(text)) and lines:
        last = lines[-1]
        while last and draw.textlength(last + "…", font=fnt) > width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


# -- vídeo -----------------------------------------------------------------
def render_panel(turn: dict, run: Run) -> Image.Image:
    img = Image.new("RGB", (W, PANEL_H), BG)
    d = ImageDraw.Draw(img)
    x, y, inner = 24, 14, W - 48
    small, body, big = font(20), font(22), font(26, bold=True)
    d.text((x, y), f"Turno {turn['turn']}", font=font(22, bold=True), fill=ACCENT)
    cost = f"US$ {float(turn.get('cost_total_usd') or 0):.4f}"
    d.text((W - 24 - d.textlength(cost, font=small), y + 2), cost, font=small, fill=DIM)
    y += 32
    goal = turn.get("goal")
    if goal:
        line = wrap(d, f"Objetivo: {goal}", small, inner, 1)
        d.text((x, y), line[0], font=small, fill=DIM)
        y += 28
    speech = clean(turn.get("speech"))
    if speech:
        for line in wrap(d, f"“{speech}”", big, inner, 2):
            d.text((x, y), line, font=big, fill=SPEECH)
            y += 32
        y += 4
    reason = clean(turn.get("reason") or turn.get("text"))
    room = max(1, (PANEL_H - 44 - y) // 27)
    for line in wrap(d, reason, body, inner, room):
        d.text((x, y), line, font=body, fill=FG)
        y += 27
    buttons = " ".join(turn.get("executed") or [])
    if buttons:
        label = f"▶ {buttons}"
        d.text((x, PANEL_H - 34), label, font=font(20, bold=True), fill=ACCENT)
    return img


def render_banner(img: Image.Image, texts: list[str]) -> None:
    if not texts:
        return
    d = ImageDraw.Draw(img)
    fnt = font(24, bold=True)
    text = "  ·  ".join(texts)
    tw = min(W - 40, int(d.textlength(text, font=fnt)) + 32)
    d.rounded_rectangle([(W - tw) // 2, 14, (W + tw) // 2, 56], radius=12, fill=(0, 0, 0))
    d.text((W // 2, 35), wrap(d, text, fnt, tw - 32, 1)[0], font=fnt, fill=ACCENT, anchor="mm")


def card(lines: list[tuple[str, int, tuple, bool]]) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    total = sum(size + 18 for _, size, _, _ in lines)
    y = (H - total) // 2
    for text, size, color, bold in lines:
        fnt = font(size, bold)
        for line in wrap(d, text, fnt, W - 80, 3):
            d.text((W // 2, y), line, font=fnt, fill=color, anchor="ma")
            y += size + 12
        y += 6
    return img


def video_frames(run: Run, since: int, until: int | None, hold_s: float, fps: int):
    """Gera (caminho do PNG, turno) na ordem, cobrindo os turnos pedidos."""
    selected = {t["turn"] for t in run.select(since, until)}
    by_part: dict[str, list[tuple[int, dict]]] = {}
    for t in run.turns:
        v = t.get("video")
        if v and v.get("part"):
            by_part.setdefault(v["part"], []).append((int(v["seq"]), t))
    produced = False
    for part in sorted(by_part):
        folder = run.path / "video" / part
        if not folder.is_dir():
            continue
        starts = sorted(by_part[part], key=lambda x: (x[0], x[1]["turn"]))
        keys = [s for s, _ in starts]
        for png in sorted(folder.glob("*.png")):
            seq = int(png.stem)
            i = bisect.bisect_left(keys, seq) - 1
            if i < 0:
                continue
            turn = starts[i][1]
            if turn["turn"] in selected:
                produced = True
                yield png, turn
    if produced:
        return
    # Sem gravação: mostra o print de cada turno por alguns segundos.
    for t in run.select(since, until):
        png = run.frame_png(t)
        if png:
            for _ in range(max(1, int(hold_s * fps))):
                yield png, t


def make_video(run: Run, out: Path, since: int = 1, until: int | None = None,
               fps: int = 30, speed: int = 1, hold_s: float = 1.5, title: str = "") -> dict:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg não encontrado (sudo apt install ffmpeg)")
    turns = run.select(since, until)
    if not turns:
        raise RuntimeError("nenhum turno nesse intervalo")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    frames = 0

    def emit(img: Image.Image, n: int = 1) -> None:
        nonlocal frames
        raw = img.tobytes()
        for _ in range(n):
            proc.stdin.write(raw)
        frames += n

    first, last = turns[0]["turn"], turns[-1]["turn"]
    try:
        emit(card([(title or "Uma IA jogando Pokémon FireRed", 40, FG, True),
                   (f"Modelo: {run.model}", 26, SPEECH, False),
                   (f"Turnos {first} a {last}", 26, DIM, False),
                   ("Ela só vê a tela, como você.", 24, DIM, False)]), int(fps * 2.5))
        panel_cache: dict[int, Image.Image] = {}
        banner_cache: dict[int, list[str]] = {}
        for i, (png, turn) in enumerate(video_frames(run, since, until, hold_s, fps)):
            if speed > 1 and i % speed:
                continue
            n = turn["turn"]
            if n not in panel_cache:
                panel_cache = {n: render_panel(turn, run)}
                banner_cache = {n: interesting_events(run, n)}
            canvas = Image.new("RGB", (W, H), BG)
            with Image.open(png) as game:
                canvas.paste(game.convert("RGB").resize((W, GAME_H), Image.NEAREST), (0, 0))
            render_banner(canvas, banner_cache[n])
            canvas.paste(panel_cache[n], (0, GAME_H))
            emit(canvas)
        end = turns[-1]
        emit(card([("Fim desta sessão", 40, FG, True),
                   (f"{len(turns)} turnos · US$ {float(end.get('cost_total_usd') or 0):.4f} no total", 26, DIM, False),
                   (f"Objetivo: {clean(end.get('goal'))}", 24, SPEECH, False)]), int(fps * 3))
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code != 0:
        raise RuntimeError(f"ffmpeg terminou com erro {code}")
    return {"frames": frames, "seconds": round(frames / fps, 1), "path": str(out)}


# -- destaques -------------------------------------------------------------
QUESTION_RE = re.compile(r"[^.!?\n]{8,220}\?")


def questions(turns: list[dict], limit: int = 15) -> list[tuple[int, str]]:
    seen, out = set(), []
    for t in turns:
        for field_name in ("speech", "reason", "reasoning"):
            for q in QUESTION_RE.findall(t.get(field_name) or ""):
                q = clean(q)
                key = q.lower()[:60]
                if key in seen:
                    continue
                seen.add(key)
                out.append((t["turn"], q))
    if len(out) > limit:  # espalha pela sessão em vez de pegar só o começo
        step = len(out) / limit
        out = [out[int(i * step)] for i in range(limit)]
    return out


def score_turn(t: dict, prev: dict | None, run: Run) -> tuple[float, list[str]]:
    why, score = [], 0.0
    evs = interesting_events(run, t["turn"])
    if evs:
        score += 5 * len(evs)
        why += evs
    names = [c.get("name") for c in t.get("tool_calls") or []]
    if prev is not None and t.get("goal") != prev.get("goal") and t.get("goal"):
        score += 3
        why.append("novo objetivo")
    if "update_notes" in names:
        score += 2
        why.append("anotou algo")
    text = " ".join([t.get("speech") or "", t.get("reason") or "", t.get("reasoning") or ""])
    if "?" in text:
        score += 2.5
        why.append("se perguntou algo")
    if clean(t.get("speech")):
        score += 1
    if prev is not None and (prev.get("screen_repeats") or 0) >= 4 and (t.get("screen_repeats") or 0) <= 1:
        score += 3
        why.append("saiu de um travamento")
    if prev is not None and prev.get("motion_warning") and not t.get("motion_warning") \
            and (t.get("screen_change") or 0) >= 0.005:
        score += 3
        why.append("saiu do lugar depois do aviso")
    elif t.get("motion_warning"):
        score += 1
        why.append("recebeu aviso de tela parada")
    if (t.get("screen_repeats") or 0) >= 6:
        score += 1
        why.append("travado")
    score += min(len(clean(t.get("reasoning"))), 900) / 450
    return score, why


def pick_highlights(run: Run, turns: list[dict], k: int = 12, min_gap: int = 3) -> list[dict]:
    scored, prev = [], None
    for t in turns:
        s, why = score_turn(t, prev, run)
        scored.append((s, t, why))
        prev = t
    picked: list[tuple[float, dict, list[str]]] = []
    for s, t, why in sorted(scored, key=lambda x: -x[0]):
        if all(abs(t["turn"] - p[1]["turn"]) >= min_gap for p in picked):
            picked.append((s, t, why))
        if len(picked) >= k:
            break
    picked.sort(key=lambda x: x[1]["turn"])
    return [{"turn": t, "why": why, "score": round(s, 2)} for s, t, why in picked]


def export_frame(run: Run, turn: dict, out_dir: Path, scale: int = 3) -> Path | None:
    png = run.frame_png(turn)
    if not png:
        return None
    out = out_dir / f"t{turn['turn']:06d}.png"
    with Image.open(png) as img:
        img.convert("RGB").resize((img.width * scale, img.height * scale), Image.NEAREST).save(out)
    return out


def make_mosaic(run: Run, highlights: list[dict], out: Path, cols: int = 3) -> Path | None:
    tiles = [(h["turn"], run.frame_png(h["turn"])) for h in highlights]
    tiles = [(t, p) for t, p in tiles if p]
    if not tiles:
        return None
    tw, th, cap = 360, 240, 64
    rows = (len(tiles) + cols - 1) // cols
    img = Image.new("RGB", (cols * tw, rows * (th + cap)), BG)
    d = ImageDraw.Draw(img)
    for i, (t, p) in enumerate(tiles):
        x, y = (i % cols) * tw, (i // cols) * (th + cap)
        with Image.open(p) as frame:
            img.paste(frame.convert("RGB").resize((tw, th), Image.NEAREST), (x, y))
        label = clean(t.get("speech")) or clean(t.get("reason"))
        d.text((x + 10, y + th + 6), f"Turno {t['turn']}", font=font(18, bold=True), fill=ACCENT)
        lines = wrap(d, label, font(16), tw - 20, 2)
        for j, line in enumerate(lines):
            d.text((x + 10, y + th + 26 + j * 18), line, font=font(16), fill=FG)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, optimize=True)
    return out


CURATOR_SYSTEM = (
    "Você edita um diário sobre uma IA (o modelo Gemini) jogando Pokémon FireRed só olhando "
    "a tela. Escreva em português do Brasil, para quem nunca viu o projeto. Use só o que está "
    "nos dados: não invente acontecimentos. Comece com uma linha de título em Markdown (# ...). "
    "Depois escreva de 2 a 4 parágrafos curtos contando a sessão, citando entre aspas frases "
    "reais do agente com o número do turno, e destacando dúvidas, erros engraçados e momentos "
    "em que ele aprendeu algo. Termine com uma frase sobre onde ele parou."
)


def curate_with_llm(llm, run: Run, turns: list[dict], highlights: list[dict],
                    qs: list[tuple[int, str]], notes: str) -> tuple[str, float]:
    chosen = {h["turn"]["turn"] for h in highlights}
    lines = [f"Turnos {turns[0]['turn']} a {turns[-1]['turn']}, modelo {run.model}.", ""]
    for t in turns:
        evs = interesting_events(run, t["turn"])
        if t["turn"] in chosen or evs or clean(t.get("speech")):
            lines.append(
                f"T{t['turn']}: botões={' '.join(t.get('executed') or [])}; "
                f"disse={clean(t.get('speech'))[:160]!r}; motivo={clean(t.get('reason'))[:300]!r}; "
                f"pensamento={clean(t.get('reasoning'))[:500]!r}; eventos={evs}")
    lines += ["", "Perguntas que ele se fez:"] + [f"T{n}: {q}" for n, q in qs]
    lines += ["", "Anotações dele no fim:", notes[:3000]]
    text = "\n".join(lines)[:40000]
    if hasattr(llm, "max_output_tokens"):
        llm.max_output_tokens = max(int(llm.max_output_tokens), 2048)
    res = llm.summarize(CURATOR_SYSTEM, text)
    return res.text.strip(), res.cost_usd


def highlights_markdown(run: Run, turns: list[dict], highlights: list[dict],
                        qs: list[tuple[int, str]], notes: str, image_base: str,
                        diary: str = "", video_url: str = "", mosaic_url: str = "") -> str:
    first, last = turns[0], turns[-1]
    out = []
    if diary:
        out += [diary, ""]
    else:
        out += [f"# Uma IA jogando Pokémon: turnos {first['turn']} a {last['turn']}", ""]
    out += [f"Modelo **{run.model}** · {len(turns)} turnos · "
            f"US$ {float(last.get('cost_total_usd') or 0):.4f} no total da execução", ""]
    if video_url:
        out += [f"▶ **[Assistir à gameplay]({video_url})**", ""]
    if mosaic_url:
        out += [f"![Mosaico dos destaques]({mosaic_url})", ""]
    out += ["## Momentos", ""]
    for h in highlights:
        t = h["turn"]
        tag = f" ({', '.join(h['why'])})" if h["why"] else ""
        out.append(f"### Turno {t['turn']}{tag}")
        if run.frame_png(t):
            out.append(f"![Turno {t['turn']}]({image_base.rstrip('/')}/t{t['turn']:06d}.png)")
        if clean(t.get("speech")):
            out.append(f"> “{clean(t['speech'])}”")
        if clean(t.get("reasoning")):
            out.append(f"**Pensou:** {clean(t['reasoning'])[:700]}")
        out.append(f"**Fez:** {' '.join(t.get('executed') or [])}, porque {clean(t.get('reason'))[:400]}")
        out.append("")
    if qs:
        out += ["## Perguntas que ele se fez", ""]
        out += [f"- **Turno {n}:** {q}" for n, q in qs]
        out.append("")
    if notes.strip():
        out += ["## O que ele anotou", "", notes.strip()[:6000], ""]
    return "\n".join(out)[:120000]


def build_showcase(run_dir: Path, out_dir: Path, since: int = 1, until: int | None = None,
                   video: bool = True, speed: int = 1, llm=None, asset_base: str = "",
                   k: int = 12, say=print) -> dict:
    run = Run.load(run_dir)
    turns = run.select(since, until)
    if not turns:
        raise RuntimeError("nenhum turno nesse intervalo")
    out_dir.mkdir(parents=True, exist_ok=True)
    highlights = pick_highlights(run, turns, k=k)
    for h in highlights:
        export_frame(run, h["turn"], out_dir)
    mosaic = make_mosaic(run, highlights, out_dir / "mosaico.png")
    qs = questions(turns)
    notes = (run.path / "notes.md").read_text(encoding="utf-8") if (run.path / "notes.md").exists() else ""
    result: dict = {"out_dir": str(out_dir), "highlights": len(highlights), "questions": len(qs),
                    "cost_usd": 0.0}
    if video:
        info = make_video(run, out_dir / "gameplay.mp4", since, until, speed=speed)
        result["video"] = info
        say(f"Vídeo: {info['path']} ({info['seconds']} s)")
    diary = ""
    if llm is not None:
        try:
            diary, cost = curate_with_llm(llm, run, turns, highlights, qs, notes)
            result["cost_usd"] = cost
        except Exception as err:  # noqa: BLE001 - o diário é opcional
            say(f"Diário com a LLM falhou ({err}); seguindo só com os destaques.")
    base = asset_base or "."
    md = highlights_markdown(run, turns, highlights, qs, notes, image_base=base, diary=diary,
                             video_url=f"{base}/gameplay.mp4" if video else "",
                             mosaic_url=f"{base}/mosaico.png" if mosaic else "")
    (out_dir / "destaques.md").write_text(md, encoding="utf-8")
    say(f"Destaques: {out_dir / 'destaques.md'} ({len(highlights)} momentos, {len(qs)} perguntas)")
    return result
