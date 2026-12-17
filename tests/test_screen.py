from PIL import Image, ImageDraw

from agent import screen
from agent.memory import AgentState, Memory, format_entry


def frame(x: int, small_dot: bool = False) -> Image.Image:
    img = Image.new("RGB", (240, 160), (40, 120, 40))
    d = ImageDraw.Draw(img)
    for i in range(0, 240, 16):  # "mapa" que rola quando o boneco anda
        d.rectangle([(i + x) % 240, 20, (i + x) % 240 + 7, 140], fill=(200, 200, 60))
    if small_dot:
        d.rectangle([118, 78, 121, 81], fill=(255, 0, 0))
    return img


def thumb(img, tmp_path, name):
    p = tmp_path / name
    img.save(p)
    return screen.thumbnail(p)


def test_change_fraction_small_vs_big(tmp_path):
    a = thumb(frame(0), tmp_path, "a.png")
    dot = thumb(frame(0, small_dot=True), tmp_path, "b.png")
    moved = thumb(frame(8), tmp_path, "c.png")
    assert screen.change_fraction(a, a) == 0
    assert screen.change_fraction(a, dot) < 0.005
    assert screen.change_fraction(a, moved) > 0.2
    assert screen.count_distinct([a, dot, moved, a], 0.005) == 2


def test_still_warning_lists_attempts():
    hist = [{"turn": 1, "buttons": ["A"], "screen_changed": True},
            {"turn": 2, "buttons": ["LEFT"], "screen_changed": False, "screen_change": 0.004},
            {"turn": 3, "buttons": ["UP"], "screen_changed": False},
            {"turn": 4, "buttons": ["LEFT"], "screen_changed": False}]
    w = screen.motion_warning(hist, 3, None)
    assert "últimas 3 jogadas" in w and "LEFT (2x)" in w and "UP" in w and "o que já tentei" in w
    assert screen.motion_warning(hist, 4, None) is None
    assert "tela quase igual" in format_entry(hist[1]) and "tela igual" in format_entry(hist[2])


def test_circling_warning_and_render():
    hist = [{"turn": t, "buttons": ["LEFT" if t % 2 else "RIGHT"], "screen_changed": True} for t in range(1, 13)]
    w = screen.motion_warning(hist, 3, (12, 2))
    assert "12 jogadas" in w and "2 imagens" in w and "círculo" in w
    m = Memory(AgentState())
    text = m.render(13, stuck_count=1, motion_warning=w)
    assert "## Avisos" in text and "círculo" in text


def with_text_box(img: Image.Image) -> Image.Image:
    img = img.copy()
    d = ImageDraw.Draw(img)
    d.rectangle([2, 112, 237, 157], fill=(255, 255, 255), outline=(80, 120, 200))
    d.text((10, 120), "MOM: ...Right. All boys leave", fill=(200, 40, 40))
    return img


def test_text_box_detected_only_with_box(tmp_path):
    plain, boxed = tmp_path / "p.png", tmp_path / "b.png"
    frame(0).save(plain)
    with_text_box(frame(0)).save(boxed)
    assert screen.text_box_fraction(plain) < 0.1
    assert screen.text_box_fraction(boxed) > 0.6
    assert screen.text_box_open(boxed, 0.35) and not screen.text_box_open(plain, 0.35)
    assert not screen.text_box_open(boxed, 0)  # 0 desliga


def test_describe_cut_names_pressed_and_skipped():
    msg = screen.describe_cut(["A", "A"], ["A", "A", "A"])
    assert "[A A]" in msg and "[A A A]" in msg and "mesma conversa" in msg


def test_grid_adds_margin_and_keeps_game_visible(tmp_path):
    import io

    from agent.loop import prepare_image

    p = tmp_path / "f.png"
    frame(0).save(p)
    plain, h1 = prepare_image(p, 2)
    gridded, h2 = prepare_image(p, 2, grid=True)
    assert h1 == h2  # o hash é da tela original, com ou sem grade
    a = Image.open(io.BytesIO(plain))
    b = Image.open(io.BytesIO(gridded)).convert("RGB")
    m = screen.GRID_MARGIN
    assert a.size == (480, 320) and b.size == (480 + m, 320 + m)
    # no meio de um quadrado o jogo aparece sem mudança; na linha da grade fica mais escuro
    assert b.getpixel((m + 40, m + 40)) == a.convert("RGB").getpixel((40, 40))
    line = b.getpixel((m + 64, m + 40))
    assert sum(line) < sum(a.convert("RGB").getpixel((64, 40)))
