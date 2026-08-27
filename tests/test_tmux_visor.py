from pathlib import Path
import unittest

import tmux_visor


class TmuxVisorModuleTests(unittest.TestCase):
    def test_dashboard_module_exists(self):
        self.assertTrue(Path(__file__).parents[1].joinpath("tmux_visor.py").is_file())

    def test_parses_active_panes_into_alphabetical_sessions(self):
        output = (
            "review\t0\tshell\t%9\t1\t0\n"
            "build\t1\tapi\t%4\t0\t1\n"
            "build\t1\tapi\t%5\t1\t1\n"
        )

        sessions = tmux_visor.parse_active_panes(output)

        self.assertEqual(
            sessions,
            [
                tmux_visor.Session("build", "1", "api", "%5", True),
                tmux_visor.Session("review", "0", "shell", "%9", False),
            ],
        )

    def test_load_sessions_uses_tmux_active_pane_format(self):
        calls = []

        def run(command):
            calls.append(command)
            return "main\t0\teditor\t%1\t1\t1\n"

        sessions = tmux_visor.load_sessions(run)

        self.assertEqual(calls, [["tmux", "list-panes", "-a", "-F", tmux_visor.PANE_FORMAT]])
        self.assertEqual(sessions, [tmux_visor.Session("main", "0", "editor", "%1", True)])

    def test_load_preview_requests_the_selected_pane_tail_with_escape_sequences(self):
        calls = []

        def run(command):
            calls.append(command)
            return "one\ntwo\n"

        preview = tmux_visor.load_preview("%7", run)

        self.assertEqual(calls, [["tmux", "capture-pane", "-p", "-e", "-t", "%7", "-S", "-15"]])
        self.assertEqual(preview, ["one", "two"])

    def test_attach_command_targets_the_session_name(self):
        session = tmux_visor.Session("work agent", "0", "shell", "%2", False)

        self.assertEqual(tmux_visor.attach_command(session), ["tmux", "attach-session", "-t", "work agent"])

    def test_new_session_command_targets_the_prompted_name(self):
        self.assertEqual(tmux_visor.new_session_command("work agent"), ["tmux", "new-session", "-s", "work agent"])

    def test_dashboard_n_prompts_for_a_new_session_name(self):
        class Screen:
            def __init__(self):
                self.timeout_values = []
                self.prompts = []

            def keypad(self, _enabled):
                pass

            def timeout(self, milliseconds):
                self.timeout_values.append(milliseconds)

            def erase(self):
                pass

            def getmaxyx(self):
                return (24, 80)

            def addnstr(self, row, _column, text, _width, style=0):
                self.prompts.append((row, text, style))

            def refresh(self):
                pass

            def getch(self):
                return ord("n")

            def move(self, _row, _column):
                pass

            def clrtoeol(self):
                pass

            def getstr(self, _row, _column, _max_length):
                return b"new work"

        def run(command):
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return "existing\t0\tshell\t%1\t1\t0\n"
            if command[:2] == ["tmux", "capture-pane"]:
                return "preview\n"
            raise AssertionError(f"unexpected command: {command}")

        original_curs_set = tmux_visor.curses.curs_set
        original_echo = tmux_visor.curses.echo
        original_noecho = tmux_visor.curses.noecho
        original_initialize_palette = tmux_visor.initialize_palette
        original_run_tmux = tmux_visor.run_tmux
        try:
            tmux_visor.curses.curs_set = lambda _visibility: None
            tmux_visor.curses.echo = lambda: None
            tmux_visor.curses.noecho = lambda: None
            tmux_visor.initialize_palette = lambda: tmux_visor.palette_for_colors(False)
            tmux_visor.run_tmux = run

            action = tmux_visor.dashboard(Screen())
        finally:
            tmux_visor.curses.curs_set = original_curs_set
            tmux_visor.curses.echo = original_echo
            tmux_visor.curses.noecho = original_noecho
            tmux_visor.initialize_palette = original_initialize_palette
            tmux_visor.run_tmux = original_run_tmux

        self.assertEqual(action, tmux_visor.NewSession("new work"))

    def test_dashboard_initially_selects_matching_session_name(self):
        class Screen:
            def keypad(self, _enabled):
                pass

            def timeout(self, _milliseconds):
                pass

            def erase(self):
                pass

            def getmaxyx(self):
                return (24, 80)

            def addnstr(self, *_args):
                pass

            def refresh(self):
                pass

            def getch(self):
                return 10

        calls = []

        def run(command):
            calls.append(command)
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return "first\t0\tshell\t%1\t1\t0\nsecond\t0\tshell\t%2\t1\t0\n"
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

            session = tmux_visor.dashboard(Screen(), "second")
        finally:
            tmux_visor.curses.curs_set = original_curs_set
            tmux_visor.initialize_palette = original_initialize_palette
            tmux_visor.run_tmux = original_run_tmux

        self.assertEqual(session.name, "second")
        self.assertIn(["tmux", "capture-pane", "-p", "-e", "-t", "%2", "-S", "-15"], calls)

    def test_dashboard_draws_restored_selection_when_list_is_shorter_than_sessions(self):
        class Screen:
            def __init__(self):
                self.lines = []

            def keypad(self, _enabled):
                pass

            def timeout(self, _milliseconds):
                pass

            def erase(self):
                pass

            def getmaxyx(self):
                return (6, 80)

            def addnstr(self, row, _column, text, _width, style=0):
                self.lines.append((row, text, style))

            def refresh(self):
                pass

            def getch(self):
                return 10

        def run(command):
            if command[:3] == ["tmux", "list-panes", "-a"]:
                return "first\t0\tshell\t%1\t1\t0\nsecond\t0\tshell\t%2\t1\t0\n"
            if command[:2] == ["tmux", "capture-pane"]:
                return "preview\n"
            raise AssertionError(f"unexpected command: {command}")

        screen = Screen()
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

        self.assertIn((3, "* second  0:shell", tmux_visor.curses.A_BOLD), screen.lines)

    def test_session_label_includes_selection_marker_and_location(self):
        session = tmux_visor.Session("build", "1", "api", "%5", True)

        self.assertEqual(tmux_visor.session_label(session, selected=True), "* build  1:api")
        self.assertEqual(tmux_visor.session_label(session, selected=False), "  build  1:api")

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

    def test_monochrome_palette_uses_no_color_pairs(self):
        palette = tmux_visor.palette_for_colors(False)

        self.assertEqual(palette.title, 0)
        self.assertEqual(palette.selected, 0)
        self.assertEqual(palette.attached, 0)
        self.assertEqual(palette.hint, 0)
        self.assertEqual(palette.error, 0)

    def test_color_palette_assigns_distinct_semantic_pairs(self):
        palette = tmux_visor.palette_for_colors(True)

        self.assertEqual(
            (
                palette.title,
                palette.selected,
                palette.attached,
                palette.hint,
                palette.error,
                palette.preview_user,
                palette.preview_assistant,
            ),
            (1, 2, 3, 4, 5, 6, 7),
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
