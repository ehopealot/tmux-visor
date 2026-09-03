from pathlib import Path
import unittest

import tmux_visor


class Screen:
    """Minimal curses window stub that records drawn strings."""

    def __init__(self, keys=(10,), size=(24, 80)):
        self.lines = []
        self.size = size
        self._keys = list(keys)

    def keypad(self, _enabled):
        pass

    def timeout(self, _milliseconds):
        pass

    def erase(self):
        pass

    def getmaxyx(self):
        return self.size

    def addnstr(self, row, col, text, _width, style=0):
        self.lines.append((row, col, text, style))

    def refresh(self):
        pass

    def getch(self):
        return self._keys.pop(0) if self._keys else ord("q")

    def move(self, _row, _col):
        pass

    def clrtoeol(self):
        pass

    def getstr(self, _row, _col, _max_length):
        return b"new work"


class DrainScreen(Screen):
    """Screen stub that models the temporary nodelay mode used by key draining."""

    def __init__(self, keys=(10,), size=(24, 80)):
        super().__init__(keys, size)
        self.input_modes = []
        self._nodelay = False

    def timeout(self, milliseconds):
        self.input_modes.append(("timeout", milliseconds))

    def nodelay(self, enabled):
        self._nodelay = enabled
        self.input_modes.append(("nodelay", enabled))

    def getch(self):
        if self._keys:
            return self._keys.pop(0)
        return -1 if self._nodelay else ord("q")


def run_dashboard(screen, sessions_output=None, previews=None, initial=None, palette=None, tmux_run=None):
    """Run one dashboard pass with tmux stubbed out, restoring module state."""

    def run(command):
        if command[:3] == ["tmux", "list-panes", "-a"]:
            return sessions_output if sessions_output is not None else "main\t0\tshell\t%1\t1\t0\t0\n"
        if command[:2] == ["tmux", "capture-pane"]:
            return previews.get(command[command.index("-t") + 1], "preview\n") if previews else "preview\n"
        raise AssertionError(f"unexpected command: {command}")

    original_curs_set = tmux_visor.curses.curs_set
    original_initialize_palette = tmux_visor.initialize_palette
    original_run_tmux = tmux_visor.run_tmux
    try:
        tmux_visor.curses.curs_set = lambda _visibility: None
        tmux_visor.initialize_palette = lambda: palette or tmux_visor.palette_for_colors(False)
        tmux_visor.run_tmux = tmux_run or run
        return tmux_visor.dashboard(screen, initial)
    finally:
        tmux_visor.curses.curs_set = original_curs_set
        tmux_visor.initialize_palette = original_initialize_palette
        tmux_visor.run_tmux = original_run_tmux


class TmuxVisorModuleTests(unittest.TestCase):
    def test_dashboard_module_exists(self):
        self.assertTrue(Path(__file__).parents[1].joinpath("tmux_visor.py").is_file())

    def test_parses_active_panes_into_alphabetical_sessions(self):
        output = (
            "review\t0\tshell\t%9\t1\t0\t0\n"
            "build\t1\tapi\t%4\t0\t1\t0\n"
            "build\t1\tapi\t%5\t1\t1\t1\n"
        )

        sessions = tmux_visor.parse_active_panes(output)

        self.assertEqual(
            sessions,
            [
                tmux_visor.Session("build", "1", "api", "%5", True, True),
                tmux_visor.Session("review", "0", "shell", "%9", False, False),
            ],
        )

    def test_parses_empty_waiting_option_as_not_waiting(self):
        sessions = tmux_visor.parse_active_panes("main\t0\tshell\t%1\t1\t0\t\n")

        self.assertEqual(sessions, [tmux_visor.Session("main", "0", "shell", "%1", False, False)])

    def test_load_sessions_uses_tmux_active_pane_format(self):
        calls = []

        def run(command):
            calls.append(command)
            return "main\t0\teditor\t%1\t1\t1\t1\n"

        sessions = tmux_visor.load_sessions(run)

        self.assertEqual(
            calls,
            [[
                "tmux",
                "list-panes",
                "-a",
                "-F",
                "#{session_name}\t#{window_index}\t#{window_name}\t#{pane_id}\t#{pane_active}\t#{session_attached}\t#{@tmux_visor_waiting}",
            ]],
        )
        self.assertEqual(sessions, [tmux_visor.Session("main", "0", "editor", "%1", True, True)])

    def test_load_preview_requests_the_selected_pane_tail_with_escape_sequences(self):
        calls = []

        def run(command):
            calls.append(command)
            return "one\ntwo\n"

        preview = tmux_visor.load_preview("%7", run, 15)

        self.assertEqual(
            calls,
            [["tmux", "capture-pane", "-p", "-e", "-J", "-t", "%7", "-S", "-17"]],
        )
        self.assertEqual(preview, ["one", "two"])

    def test_load_preview_returns_only_the_requested_tail(self):
        def run(_command):
            return "\n".join(f"line{i}" for i in range(1, 21)) + "\n"

        preview = tmux_visor.load_preview("%7", run, 5)

        self.assertEqual(preview, ["line16", "line17", "line18", "line19", "line20"])

    def test_load_preview_offset_freezes_the_window_above_the_tail(self):
        def run(_command):
            return "\n".join(f"line{i}" for i in range(1, 21)) + "\n"

        preview = tmux_visor.load_preview("%7", run, 5, offset=3)

        self.assertEqual(preview, ["line13", "line14", "line15", "line16", "line17"])

    def test_attach_command_targets_the_session_name(self):
        session = tmux_visor.Session("work agent", "0", "shell", "%2", False)

        self.assertEqual(tmux_visor.attach_command(session), ["tmux", "attach-session", "-t", "work agent"])

    def test_new_session_command_targets_the_prompted_name(self):
        self.assertEqual(tmux_visor.new_session_command("work agent"), ["tmux", "new-session", "-s", "work agent"])

    def test_kill_session_command_targets_the_selected_session_name(self):
        session = tmux_visor.Session("work agent", "0", "shell", "%2", False)

        self.assertEqual(tmux_visor.kill_session_command(session), ["tmux", "kill-session", "-t", "work agent"])

    def test_clear_waiting_command_unsets_the_selected_session_waiting_option(self):
        session = tmux_visor.Session("work agent", "0", "shell", "%2", False, True)

        self.assertEqual(
            tmux_visor.clear_waiting_command(session),
            ["tmux", "set-option", "-u", "-t", "work agent", "@tmux_visor_waiting"],
        )

    def test_dashboard_k_confirms_and_kills_the_selected_session_by_default(self):
        action = run_dashboard(Screen(keys=[ord("k"), 10]))

        self.assertEqual(action, tmux_visor.KillSession("main"))

    def test_dashboard_k_can_be_cancelled(self):
        action = run_dashboard(Screen(keys=[ord("k"), ord("n")]))

        self.assertIsNone(action)

    def test_compute_columns_fits_as_many_columns_as_possible(self):
        self.assertEqual(tmux_visor.compute_columns(5, 100), (4, 24))
        self.assertEqual(tmux_visor.compute_columns(2, 200), (2, 99))
        self.assertEqual(tmux_visor.compute_columns(10, 55), (2, 27))
        self.assertEqual(tmux_visor.compute_columns(5, 20), (0, 0))
        self.assertEqual(tmux_visor.compute_columns(0, 100), (0, 0))

    def test_clamp_window_keeps_selection_visible_with_minimal_movement(self):
        self.assertEqual(tmux_visor.clamp_window(0, 5, 3, 10), 3)
        self.assertEqual(tmux_visor.clamp_window(3, 4, 3, 10), 3)
        self.assertEqual(tmux_visor.clamp_window(0, 9, 3, 10), 7)
        self.assertEqual(tmux_visor.clamp_window(7, 0, 3, 10), 0)
        self.assertEqual(tmux_visor.clamp_window(0, 0, 5, 2), 0)

    def test_session_rows_include_marker_dot_and_location(self):
        session = tmux_visor.Session("build", "1", "api", "%5", True)

        self.assertEqual(tmux_visor.session_row(session, selected=True), "▸ ● build")
        self.assertEqual(tmux_visor.session_row(session, selected=False), "  ● build")
        self.assertEqual(tmux_visor.session_window_label(session), "1:api")
        self.assertEqual(tmux_visor.session_label(session, selected=True), "▸ ● build  1:api")

    def test_unattached_sessions_show_a_hollow_dot(self):
        session = tmux_visor.Session("review", "0", "shell", "%9", False)

        self.assertEqual(tmux_visor.session_row(session, selected=False), "  ○ review")

    def test_dashboard_n_prompts_for_a_new_session_name(self):
        screen = Screen(keys=[ord("n")])
        screen.echo = None

        original_echo = tmux_visor.curses.echo
        original_noecho = tmux_visor.curses.noecho
        try:
            tmux_visor.curses.echo = lambda: None
            tmux_visor.curses.noecho = lambda: None
            action = run_dashboard(screen)
        finally:
            tmux_visor.curses.echo = original_echo
            tmux_visor.curses.noecho = original_noecho

        self.assertEqual(action, tmux_visor.NewSession("new work"))
        self.assertTrue(any(text.startswith("New session name: ") for _row, _col, text, _style in screen.lines))

    def test_dashboard_initially_selects_matching_session_name(self):
        screen = Screen(keys=[10])
        output = "first\t0\tshell\t%1\t1\t0\t0\nsecond\t0\tshell\t%2\t1\t0\t0\n"

        session = run_dashboard(screen, sessions_output=output, previews={"%2": "chosen\n"}, initial="second")

        self.assertEqual(session.name, "second")

    def test_dashboard_captures_the_selected_pane_for_preview_columns(self):
        calls = []
        screen = Screen(keys=[10])
        output = "first\t0\tshell\t%1\t1\t0\t0\nsecond\t0\tshell\t%2\t1\t0\t0\n"

        def run(command):
            calls.append(command)
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return output
            if command[:2] == ["tmux", "capture-pane"]:
                return "preview\n"
            raise AssertionError(f"unexpected command: {command}")

        original_curs_set = tmux_visor.curses.curs_set
        original_initialize_palette = tmux_visor.initialize_palette
        original_run_tmux = tmux_visor.run_tmux
        try:
            tmux_visor.curses.curs_set = lambda _visibility: None
            tmux_visor.initialize_palette = lambda: tmux_visor.palette_for_colors(False)
            tmux_visor.run_tmux = run
            tmux_visor.dashboard(screen, "second")
        finally:
            tmux_visor.curses.curs_set = original_curs_set
            tmux_visor.initialize_palette = original_initialize_palette
            tmux_visor.run_tmux = original_run_tmux

        # Height 24 leaves 19 preview rows; two columns are captured live.
        self.assertIn(["tmux", "capture-pane", "-p", "-e", "-J", "-t", "%1", "-S", "-23"], calls)
        self.assertIn(["tmux", "capture-pane", "-p", "-e", "-J", "-t", "%2", "-S", "-23"], calls)

    def test_dashboard_right_arrow_selects_the_next_session(self):
        screen = Screen(keys=[tmux_visor.curses.KEY_RIGHT, 10])
        output = "first\t0\tshell\t%1\t1\t0\t0\nsecond\t0\tshell\t%2\t1\t0\t0\n"

        action = run_dashboard(screen, sessions_output=output)

        self.assertEqual(action.name, "second")

    def test_dashboard_restores_refresh_timeout_after_draining_an_arrow_key(self):
        screen = DrainScreen(keys=[tmux_visor.curses.KEY_RIGHT, -1, ord("q"), -1])

        run_dashboard(screen)

        self.assertEqual(
            screen.input_modes[:4],
            [
                ("timeout", tmux_visor.REFRESH_MS),
                ("nodelay", True),
                ("nodelay", False),
                ("timeout", tmux_visor.REFRESH_MS),
            ],
        )

    def test_dashboard_highlights_the_selected_row_and_column(self):
        screen = Screen(keys=[10], size=(24, 100))
        output = "first\t0\tshell\t%1\t1\t0\t0\nsecond\t0\tshell\t%2\t1\t1\t0\n"

        run_dashboard(screen, sessions_output=output, initial="second")

        selected_rows = [text for row, col, text, _style in screen.lines if col == 0 and 2 <= row]
        self.assertTrue(any(text.startswith("▸ ● second") for text in selected_rows))
        selected_header = [
            text for row, _col, text, style in screen.lines if row == 2 and "▸ second" in text and style
        ]
        self.assertTrue(selected_header)

    def test_selected_preview_column_is_enclosed_by_a_border(self):
        screen = Screen()
        session = tmux_visor.Session("work", "0", "shell", "%1", False)

        tmux_visor.draw_preview_column(
            screen,
            tmux_visor.palette_for_colors(False),
            session,
            True,
            col=10,
            width=20,
            row_header=2,
            row_text_top=4,
            row_bottom=8,
            lines=["preview"],
            offset=0,
        )

        drawn = {(row, col): text for row, col, text, _style in screen.lines}
        self.assertTrue(drawn[(2, 10)].startswith("╭"))
        self.assertEqual(drawn[(3, 10)], "│")
        self.assertEqual(drawn[(3, 29)], "│")
        self.assertEqual(drawn[(8, 10)], "╰" + "─" * 18 + "╯")
        self.assertEqual(drawn[(7, 11)], "preview")

    def test_visible_waiting_session_uses_waiting_color_for_its_list_row_and_preview_box(self):
        original_color_pair = tmux_visor.curses.color_pair
        try:
            tmux_visor.curses.color_pair = lambda pair: pair * 100
            palette = tmux_visor.Palette(1, 2, 3, 4, 5, 6, 7, 8, waiting=9)
            normal = tmux_visor.Session("normal", "0", "shell", "%1", False)
            waiting = tmux_visor.Session("waiting", "0", "shell", "%2", False, True)
            list_screen = Screen()
            tmux_visor.draw_session_list(
                list_screen, palette, [normal, waiting], selected=0,
                row_top=2, row_bottom=3, width=24, list_start=0, blink_on=True,
            )
            preview_screen = Screen()
            tmux_visor.draw_preview_column(
                preview_screen, palette, waiting, False, col=10, width=20,
                row_header=2, row_text_top=4, row_bottom=8, lines=["preview"], offset=0,
                blink_on=True,
            )
        finally:
            tmux_visor.curses.color_pair = original_color_pair

        waiting_row_styles = [style for row, _col, _text, style in list_screen.lines if row == 3]
        self.assertTrue(waiting_row_styles)
        self.assertEqual(set(waiting_row_styles), {900})
        preview = {(row, col): (text, style) for row, col, text, style in preview_screen.lines}
        self.assertEqual(preview[(2, 10)][1], 900)
        self.assertEqual(preview[(8, 10)][1], 900)
        for row in range(3, 8):
            self.assertEqual(preview[(row, 10)][1], 900)
            self.assertEqual(preview[(row, 29)][1], 900)

    def test_hidden_waiting_session_matches_normal_unselected_rendering(self):
        original_color_pair = tmux_visor.curses.color_pair
        try:
            tmux_visor.curses.color_pair = lambda pair: pair * 100
            palette = tmux_visor.Palette(1, 2, 3, 4, 5, 6, 7, 8, waiting=9)
            selected = tmux_visor.Session("selected", "0", "shell", "%1", False)
            normal = tmux_visor.Session("waiting", "0", "shell", "%2", False)
            waiting = tmux_visor.Session("waiting", "0", "shell", "%2", False, True)
            normal_list, waiting_list = Screen(), Screen()
            tmux_visor.draw_session_list(
                normal_list, palette, [selected, normal], 0, 2, 3, 24, 0, blink_on=False,
            )
            tmux_visor.draw_session_list(
                waiting_list, palette, [selected, waiting], 0, 2, 3, 24, 0, blink_on=False,
            )
            normal_preview, waiting_preview = Screen(), Screen()
            tmux_visor.draw_preview_column(
                normal_preview, palette, normal, False, 10, 20, 2, 4, 8, ["preview"], 0,
                blink_on=False,
            )
            tmux_visor.draw_preview_column(
                waiting_preview, palette, waiting, False, 10, 20, 2, 4, 8, ["preview"], 0,
                blink_on=False,
            )
        finally:
            tmux_visor.curses.color_pair = original_color_pair

        self.assertEqual(waiting_list.lines, normal_list.lines)
        self.assertEqual(waiting_preview.lines, normal_preview.lines)

    def test_selected_waiting_session_blinks_its_list_row_but_not_preview(self):
        original_color_pair = tmux_visor.curses.color_pair
        try:
            tmux_visor.curses.color_pair = lambda pair: pair * 100
            palette = tmux_visor.Palette(1, 2, 3, 4, 5, 6, 7, 8, waiting=9)
            normal = tmux_visor.Session("waiting", "0", "shell", "%2", False)
            waiting = tmux_visor.Session("waiting", "0", "shell", "%2", False, True)
            normal_list, visible_waiting_list, hidden_waiting_list = Screen(), Screen(), Screen()
            tmux_visor.draw_session_list(normal_list, palette, [normal], 0, 2, 2, 24, 0, blink_on=True)
            tmux_visor.draw_session_list(visible_waiting_list, palette, [waiting], 0, 2, 2, 24, 0, blink_on=True)
            tmux_visor.draw_session_list(hidden_waiting_list, palette, [waiting], 0, 2, 2, 24, 0, blink_on=False)
            normal_preview, waiting_preview = Screen(), Screen()
            tmux_visor.draw_preview_column(
                normal_preview, palette, normal, True, 10, 20, 2, 4, 8, ["preview"], 0, blink_on=True,
            )
            tmux_visor.draw_preview_column(
                waiting_preview, palette, waiting, True, 10, 20, 2, 4, 8, ["preview"], 0, blink_on=True,
            )
        finally:
            tmux_visor.curses.color_pair = original_color_pair

        self.assertTrue(waiting.waiting)
        self.assertNotEqual(visible_waiting_list.lines, normal_list.lines)
        self.assertEqual({style for _row, _col, _text, style in visible_waiting_list.lines}, {900})
        self.assertEqual(hidden_waiting_list.lines, normal_list.lines)
        self.assertEqual(waiting_preview.lines, normal_preview.lines)

    def test_dashboard_clears_waiting_state_before_returning_selected_session(self):
        waiting = tmux_visor.Session("waiting", "0", "shell", "%2", False, True)
        calls = []

        def run(command):
            calls.append(command)
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return "waiting\t0\tshell\t%2\t1\t0\t1\n"
            if command[:2] == ["tmux", "capture-pane"]:
                return "preview\n"
            if command == tmux_visor.clear_waiting_command(waiting):
                return ""
            raise AssertionError(f"unexpected command: {command}")

        action = run_dashboard(Screen(keys=[10]), tmux_run=run)

        self.assertEqual(action, waiting)
        self.assertEqual(calls[-1], tmux_visor.clear_waiting_command(waiting))
        self.assertEqual(calls.count(tmux_visor.clear_waiting_command(waiting)), 1)

    def test_dashboard_keeps_waiting_session_in_dashboard_when_clearing_fails(self):
        waiting = tmux_visor.Session("waiting", "0", "shell", "%2", False, True)
        calls = []

        def run(command):
            calls.append(command)
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return "waiting\t0\tshell\t%2\t1\t0\t1\n"
            if command[:2] == ["tmux", "capture-pane"]:
                return "preview\n"
            if command == tmux_visor.clear_waiting_command(waiting):
                raise RuntimeError("cannot clear waiting state")
            raise AssertionError(f"unexpected command: {command}")

        screen = Screen(keys=[10, ord("q")])
        action = run_dashboard(screen, tmux_run=run)

        self.assertIsNone(action)
        self.assertEqual(calls.count(tmux_visor.clear_waiting_command(waiting)), 1)
        self.assertFalse(any(command[:2] == ["tmux", "attach-session"] for command in calls))
        self.assertTrue(any("tmux: cannot clear waiting state" in text for _row, _col, text, _style in screen.lines))

    def test_dashboard_holds_clear_waiting_error_until_a_key_is_pressed(self):
        waiting = tmux_visor.Session("waiting", "0", "shell", "%2", False, True)

        def run(command):
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return "waiting\t0\tshell\t%2\t1\t0\t1\n"
            if command[:2] == ["tmux", "capture-pane"]:
                return "preview\n"
            if command == tmux_visor.clear_waiting_command(waiting):
                raise RuntimeError("cannot clear waiting state")
            raise AssertionError(f"unexpected command: {command}")

        screen = Screen(keys=[10, -1, -1, ord("q")])
        action = run_dashboard(screen, tmux_run=run)

        self.assertIsNone(action)
        errors = [text for _row, _col, text, _style in screen.lines if "tmux: cannot clear waiting state" in text]
        self.assertGreaterEqual(len(errors), 2)

    def test_dashboard_renders_clear_error_before_processing_drained_followup_key(self):
        waiting = tmux_visor.Session("waiting", "0", "shell", "%2", False, True)

        def run(command):
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return "waiting\t0\tshell\t%2\t1\t0\t1\n"
            if command[:2] == ["tmux", "capture-pane"]:
                return "preview\n"
            if command == tmux_visor.clear_waiting_command(waiting):
                raise RuntimeError("cannot clear waiting state")
            raise AssertionError(f"unexpected command: {command}")

        screen = DrainScreen(keys=[10, ord("q"), -1, ord("q"), -1])

        self.assertIsNone(run_dashboard(screen, tmux_run=run))
        self.assertTrue(any("tmux: cannot clear waiting state" in text for _row, _col, text, _style in screen.lines))

    def test_dashboard_reports_scrolled_preview_state(self):
        screen = Screen(keys=[tmux_visor.curses.KEY_PPAGE, 10])

        action = run_dashboard(screen)

        self.assertEqual(action.name, "main")
        states = [text for _row, _col, text, _style in screen.lines if "1/1" in text]
        self.assertTrue(any("↑ scrolled" in text for text in states))

    def test_dashboard_quit_key_returns_none(self):
        self.assertIsNone(run_dashboard(Screen(keys=[ord("q")])))

    def test_main_returns_to_dashboard_after_attached_session_detaches(self):
        session = tmux_visor.Session("work", "0", "shell", "%2", False)
        selections = [session, None]
        attach_calls = []

        def wrapper(_dashboard, *_args):
            return selections.pop(0)

        def run(command, **kwargs):
            attach_calls.append((command, kwargs))

        original_wrapper = tmux_visor.curses.wrapper
        original_run = tmux_visor.subprocess.run
        try:
            tmux_visor.curses.wrapper = wrapper
            tmux_visor.subprocess.run = run

            self.assertEqual(tmux_visor.main(), 0)
        finally:
            tmux_visor.curses.wrapper = original_wrapper
            tmux_visor.subprocess.run = original_run

        self.assertEqual(
            attach_calls,
            [
                (
                    ["tmux", "attach-session", "-t", "work"],
                    {"stdout": tmux_visor.subprocess.DEVNULL, "stderr": tmux_visor.subprocess.DEVNULL},
                )
            ],
        )
        self.assertEqual(selections, [])

    def test_main_reopens_dashboard_with_last_attached_session_selected(self):
        second = tmux_visor.Session("second", "0", "shell", "%2", False)
        selections = [second, None]
        dashboard_args = []

        def wrapper(_dashboard, *args):
            dashboard_args.append(args)
            return selections.pop(0)

        original_wrapper = tmux_visor.curses.wrapper
        original_run = tmux_visor.subprocess.run
        try:
            tmux_visor.curses.wrapper = wrapper
            tmux_visor.subprocess.run = lambda _command, **_kwargs: None

            self.assertEqual(tmux_visor.main(), 0)
        finally:
            tmux_visor.curses.wrapper = original_wrapper
            tmux_visor.subprocess.run = original_run

        self.assertEqual(dashboard_args, [(None,), ("second",)])

    def test_main_starts_new_session_requested_by_dashboard(self):
        selections = [tmux_visor.NewSession("new work"), None]
        run_calls = []

        def wrapper(_dashboard, *_args):
            return selections.pop(0)

        def run(command, **kwargs):
            run_calls.append((command, kwargs))

        original_wrapper = tmux_visor.curses.wrapper
        original_run = tmux_visor.subprocess.run
        try:
            tmux_visor.curses.wrapper = wrapper
            tmux_visor.subprocess.run = run

            self.assertEqual(tmux_visor.main(), 0)
        finally:
            tmux_visor.curses.wrapper = original_wrapper
            tmux_visor.subprocess.run = original_run

        self.assertEqual(run_calls, [(["tmux", "new-session", "-s", "new work"], {})])

    def test_main_kills_a_confirmed_session_and_reopens_dashboard(self):
        session = tmux_visor.KillSession("work")
        selections = [session, None]
        run_calls = []

        def wrapper(_dashboard, *_args):
            return selections.pop(0)

        def run(command, **kwargs):
            run_calls.append((command, kwargs))

        original_wrapper = tmux_visor.curses.wrapper
        original_run = tmux_visor.subprocess.run
        try:
            tmux_visor.curses.wrapper = wrapper
            tmux_visor.subprocess.run = run

            self.assertEqual(tmux_visor.main(), 0)
        finally:
            tmux_visor.curses.wrapper = original_wrapper
            tmux_visor.subprocess.run = original_run

        self.assertEqual(run_calls, [(["tmux", "kill-session", "-t", "work"], {})])

    def test_waiting_palette_uses_bright_blue_with_256_colors_and_blue_otherwise(self):
        original_has_colors = tmux_visor.curses.has_colors
        original_start_color = tmux_visor.curses.start_color
        original_use_default_colors = tmux_visor.curses.use_default_colors
        original_init_pair = tmux_visor.curses.init_pair
        had_colors = hasattr(tmux_visor.curses, "COLORS")
        original_colors = getattr(tmux_visor.curses, "COLORS", None)
        pairs = []
        try:
            tmux_visor.curses.has_colors = lambda: True
            tmux_visor.curses.start_color = lambda: None
            tmux_visor.curses.use_default_colors = lambda: None
            tmux_visor.curses.init_pair = lambda pair, foreground, background: pairs.append(
                (pair, foreground, background)
            )
            for colors, expected in ((256, 39), (8, tmux_visor.curses.COLOR_BLUE)):
                tmux_visor.curses.COLORS = colors
                palette = tmux_visor.initialize_palette()
                self.assertIn((palette.waiting, expected, -1), pairs)
        finally:
            tmux_visor.curses.has_colors = original_has_colors
            tmux_visor.curses.start_color = original_start_color
            tmux_visor.curses.use_default_colors = original_use_default_colors
            tmux_visor.curses.init_pair = original_init_pair
            if had_colors:
                tmux_visor.curses.COLORS = original_colors
            else:
                del tmux_visor.curses.COLORS

    def test_monochrome_palette_uses_no_color_pairs(self):
        palette = tmux_visor.palette_for_colors(False)

        self.assertEqual(
            (palette.title, palette.selected, palette.attached, palette.hint, palette.error, palette.dim),
            (0, 0, 0, 0, 0, 0),
        )

    def test_color_palette_assigns_distinct_semantic_pairs(self):
        palette = tmux_visor.palette_for_colors(True)

        self.assertEqual(
            (
                palette.title,
                palette.selected,
                palette.attached,
                palette.hint,
                palette.error,
                palette.dim,
                palette.preview_user,
                palette.preview_assistant,
                palette.waiting,
            ),
            (1, 2, 3, 4, 5, 6, 7, 8, 9),
        )

    def test_ansi_segments_strip_sgr_codes_and_apply_color_attributes(self):
        original_color_pair = tmux_visor.curses.color_pair
        try:
            tmux_visor.curses.color_pair = lambda pair: pair * 100

            self.assertEqual(
                tmux_visor.ansi_segments("plain \x1b[31mred\x1b[0m plain", 0, True),
                [
                    ("plain ", 0),
                    ("red", 1100),
                    (" plain", 0),
                ],
            )
        finally:
            tmux_visor.curses.color_pair = original_color_pair

    def test_ansi_segments_preserve_text_when_colors_are_disabled(self):
        self.assertEqual(tmux_visor.ansi_segments("\x1b[32mgreen\x1b[0m", 0, False), [("green", 0)])

    def test_strip_sgr_removes_osc_and_other_escape_sequences(self):
        line = "\x1b]8;;http://example.com\x1b\\link\x1b]8;;\x1b\\\x1b[31mred\x1b[0m\x1b[2K"

        self.assertEqual(tmux_visor.strip_sgr(line), "linkred")

    def test_preview_roles_continue_until_next_role_header(self):
        lines = [
            "user",
            "can you fix this?",
            "",
            "assistant",
            "I can fix that.",
            "still assistant",
            "tool output with no role",
            "User:",
            "thanks",
        ]

        self.assertEqual(
            tmux_visor.preview_roles(lines),
            ["user", "user", "user", "assistant", "assistant", "assistant", "assistant", "user", "user"],
        )

    def test_preview_roles_detect_boxed_pi_role_headers(self):
        lines = ["╭─ user ─╮", "hello", "▌ assistant", "hi"]

        self.assertEqual(tmux_visor.preview_roles(lines), ["user", "user", "assistant", "assistant"])

    def test_preview_roles_ignore_ansi_colors_around_headers(self):
        lines = ["\x1b[36m╭─ user ─╮\x1b[0m", "hello"]

        self.assertEqual(tmux_visor.preview_roles(lines), ["user", "user"])


if __name__ == "__main__":
    unittest.main()
