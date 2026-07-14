from __future__ import annotations

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from pokemon_agent.actions import Action
from pokemon_agent.agents import DeepSeekAgent, OpenAIAgent, RuleAgent
from pokemon_agent.ipc import FileIPC
from pokemon_agent.game_context import GameContextTracker
from pokemon_agent.vision import analyze_screen


class ActionTests(unittest.TestCase):
    def test_normalizes_and_limits_action(self) -> None:
        action = Action(" up ", 999, "teste")
        self.assertEqual(action.button, "UP")
        self.assertEqual(action.frames, 120)

    def test_rejects_unknown_button(self) -> None:
        with self.assertRaises(ValueError):
            Action("X", 2)


class IPCTests(unittest.TestCase):
    def test_reads_state_and_writes_protocol(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            ipc = FileIPC(Path(directory))
            state = {"frame": 30, "playerX": 4, "playerY": 8}
            ipc.state_path.write_text(json.dumps(state), encoding="utf-8")
            self.assertEqual(ipc.read_state(), state)

            action_id = ipc.send_action(Action("A", 4))
            self.assertEqual(
                ipc.action_path.read_text(encoding="ascii"), f"{action_id}|A|4\n"
            )

    def test_retries_when_windows_temporarily_locks_action_file(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            ipc = FileIPC(Path(directory))
            with patch(
                "pokemon_agent.ipc.os.replace",
                side_effect=[PermissionError("locked"), None],
            ) as replace:
                ipc.send_action(Action("A", 2))
            self.assertEqual(replace.call_count, 2)


class AgentTests(unittest.TestCase):
    def test_rule_agent_always_returns_action(self) -> None:
        agent = RuleAgent()
        for _ in range(20):
            self.assertIsInstance(agent.decide({"frame": 1}, []), Action)

    def test_extracts_responses_api_text(self) -> None:
        response = {
            "output": [
                {"content": [{"type": "output_text", "text": '{"button":"A"}'}]}
            ]
        }
        self.assertEqual(OpenAIAgent._output_text(response), '{"button":"A"}')

    def test_extracts_deepseek_chat_completion_text(self) -> None:
        response = {
            "choices": [{"message": {"content": '{"button":"LEFT"}'}}]
        }
        self.assertEqual(DeepSeekAgent._output_text(response), '{"button":"LEFT"}')


class GameContextTests(unittest.TestCase):
    def test_blocks_movement_and_bootstraps_when_position_is_zero(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        state = tracker.enrich({"frame": 10, "playerX": 0, "playerY": 0})
        self.assertFalse(state["gameContext"]["movementAllowed"])
        self.assertEqual(tracker.automatic_action(state).button, "START")
        self.assertEqual(tracker.automatic_action(state).button, "A")

    def test_returns_control_to_agent_on_valid_map_position(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        state = tracker.enrich({"frame": 20, "playerX": 7, "playerY": 5})
        self.assertTrue(state["gameContext"]["movementAllowed"])
        self.assertIsNone(tracker.automatic_action(state))

    def test_prepares_gender_actions(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        tracker.prepare_gender("girl")
        state = tracker.enrich({"frame": 30, "playerX": 0, "playerY": 0})
        direction = tracker.automatic_action(state)
        confirmation = tracker.automatic_action(state)
        self.assertEqual((direction.button, direction.frames), ("DOWN", 8))
        self.assertEqual((confirmation.button, confirmation.frames), ("A", 6))

    def test_boy_selection_first_forces_cursor_up(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        tracker.prepare_gender("boy")
        state = tracker.enrich({"frame": 30, "playerX": 0, "playerY": 0})
        self.assertEqual(tracker.automatic_action(state).button, "UP")
        self.assertEqual(tracker.automatic_action(state).button, "A")

    def test_name_sequence_clears_types_and_confirms(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        tracker.prepare_name("RED")
        state = tracker.enrich({"frame": 40, "playerX": 0, "playerY": 0})
        actions = []
        while True:
            action = tracker.automatic_action(state)
            if action is None:
                break
            actions.append(action.button)
            if len(actions) >= 3 and actions[-3:] == ["START", "START", "A"]:
                break
        self.assertEqual(actions[:7], ["B"] * 7)
        self.assertEqual(actions[-3:], ["START", "START", "A"])

    def test_rival_name_cannot_repeat_player_name(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        tracker.prepare_name("RED", role="player")
        tracker._name_actions.clear()
        tracker.prepare_name("RED", role="rival")
        reasons = [action.reason for action in tracker._name_actions]
        self.assertTrue(any("BLUE" in reason for reason in reasons))

    def test_name_roles_are_player_then_rival(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        self.assertEqual(tracker._next_name_role(), "player")
        tracker._completed_name_roles.add("player")
        self.assertEqual(tracker._next_name_role(), "rival")
        tracker._completed_name_roles.add("rival")
        self.assertIsNone(tracker._next_name_role())

    def test_gender_is_only_requested_on_gender_screen(self) -> None:
        tracker = GameContextTracker(Path("missing-screen.png"))
        intro = {
            "gameContext": {
                "movementAllowed": False,
                "screenStableSteps": 1,
                "screenType": "unknown",
            }
        }
        gender = {
            "gameContext": {
                "movementAllowed": False,
                "screenStableSteps": 1,
                "screenType": "gender_select",
            }
        }
        self.assertFalse(tracker.needs_gender(intro))
        self.assertTrue(tracker.needs_gender(gender))


class VisionTests(unittest.TestCase):
    def test_distinguishes_gender_menu_from_name_keyboard(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / "screen.png"
            pixels = bytearray([232, 248, 240] * 240 * 160)
            _paint(pixels, (20, 70, 180, 145), (95, 150, 190))
            _paint(pixels, (185, 70, 239, 155), (240, 240, 240))
            _write_rgb_png(path, pixels)
            self.assertEqual(analyze_screen(path).screen_type, "gender_select")

            _paint(pixels, (40, 25, 215, 63), (255, 255, 255))
            _write_rgb_png(path, pixels)
            self.assertEqual(analyze_screen(path).screen_type, "name_entry")

    def test_semantic_fingerprint_ignores_animation_outside_dialogue(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / "screen.png"
            pixels = bytearray([255, 255, 255] * 240 * 160)
            _write_rgb_png(path, pixels)
            first = analyze_screen(path)

            outside = (20 * 240 + 220) * 3
            pixels[outside : outside + 3] = b"\x00\x00\x00"
            _write_rgb_png(path, pixels)
            second = analyze_screen(path)
            self.assertEqual(first.content_fingerprint, second.content_fingerprint)

            inside = (120 * 240 + 40) * 3
            pixels[inside : inside + 3] = b"\xff\x00\x00"
            _write_rgb_png(path, pixels)
            colored_cursor = analyze_screen(path)
            self.assertEqual(second.content_fingerprint, colored_cursor.content_fingerprint)

            pixels[inside : inside + 3] = b"\x00\x00\x00"
            _write_rgb_png(path, pixels)
            third = analyze_screen(path)
            self.assertNotEqual(colored_cursor.content_fingerprint, third.content_fingerprint)


def _write_rgb_png(path: Path, pixels: bytearray) -> None:
    width, height = 240, 160
    raw = b"".join(
        b"\x00" + bytes(pixels[row * width * 3 : (row + 1) * width * 3])
        for row in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def _paint(
    pixels: bytearray,
    box: tuple[int, int, int, int],
    color: tuple[int, int, int],
) -> None:
    left, top, right, bottom = box
    for y in range(top, bottom):
        for x in range(left, right):
            offset = (y * 240 + x) * 3
            pixels[offset : offset + 3] = bytes(color)


if __name__ == "__main__":
    unittest.main()
