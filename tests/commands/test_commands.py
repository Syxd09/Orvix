"""Comprehensive verification of all ORVIX allowlisted voice commands."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "native" / "orvix-core"))
import commands as c  # noqa: E402


def run_all_checks() -> None:
    chords: list[tuple[int, ...]] = []
    opened_urls: list[str] = []
    launched_apps: list[str] = []

    with (
        patch.object(c, "_send_vk_chord", side_effect=lambda *vks: chords.append(vks)),
        patch.object(c.webbrowser, "open", side_effect=lambda u: opened_urls.append(u) or True),
        patch.object(c, "_launch_allowlisted_app", side_effect=lambda a: launched_apps.append(a) or (a == "slack")),
        patch.object(c.ctypes, "windll", create=True),
    ):
        cases = [
            ("send it", "key:enter (send it)"),
            ("enter", "key:enter (enter)"),
            ("send", "key:enter (send)"),
            ("submit", "key:enter (submit)"),
            ("press enter", "key:enter (press enter)"),
            ("new line", "key:enter (new line)"),
            ("new paragraph", "key:new_paragraph"),
            ("press escape", "key:escape"),
            ("press tab", "key:tab"),
            ("next field", "key:tab"),
            ("press command c", "chord:command+C"),
            ("press control v", "chord:control+V"),
            ("press option a", "chord:option+A"),
            ("press shift 5", "chord:shift+5"),
            ("select all", "edit:select_all"),
            ("select the line", "edit:select_line"),
            ("select the last word", "edit:select_last_word"),
            ("delete the last word", "edit:delete_last_word"),
            ("delete the line", "edit:delete_line"),
            ("delete the whole line", "edit:delete_line"),
            ("start over", "edit:start_over"),
            ("open Slack", "app:slack"),
            ("open Gmail", "web:https://mail.google.com"),
            ("open youtube.com", "web:https://youtube.com"),
            ("youtube dot com", "web:https://youtube.com"),
            ("open Chrome and go to x.com", "web:https://x.com"),
            ("open notion", "web:https://notion.com"),
            ("start a meeting", "web:meet.new"),
            ("new tab", "browser:new_tab"),
            ("close tab", "browser:close_tab"),
            ("next tab", "browser:next_tab"),
            ("previous tab", "browser:previous_tab"),
            ("reload", "browser:reload"),
            ("refresh", "browser:reload"),
            ("minimize this", "window:minimize"),
            ("close this", "window:close"),
            ("quit this", "window:close"),
            ("show desktop", "system:show_desktop"),
            ("switch window", "system:switch_window"),
            ("volume up", "audio:volume_up_10"),
            ("volume down", "audio:volume_down_10"),
            ("volume 50", "audio:volume_50"),
            ("mute", "audio:mute"),
            ("unmute", "audio:unmute"),
            ("lock screen", "system:lock_screen"),
            ("Infina send it", "key:enter (send it)"),
            ("Orvix select all", "edit:select_all"),
        ]

        for spoken, expected in cases:
            got = c.try_execute_command(spoken)
            assert got == expected, f"Mismatch for {spoken!r}: expected {expected!r}, got {got!r}"

        # Ensure normal dictation sentences are NOT hijacked as commands
        non_commands = [
            "I will send it tomorrow",
            "Please select all the apples from the basket",
            "Can you turn the volume up later",
            "We should start a meeting next week",
        ]
        for sentence in non_commands:
            assert c.try_execute_command(sentence) is None, f"False positive command on {sentence!r}"

    print(f"ALL {len(cases)} COMMANDS + {len(non_commands)} NON-COMMAND GUARDS PASSED")


if __name__ == "__main__":
    run_all_checks()
