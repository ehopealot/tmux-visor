from pathlib import Path
import unittest

import tmux_visor


class TmuxVisorModuleTests(unittest.TestCase):
    def test_dashboard_module_exists(self):
        self.assertTrue(Path(__file__).parents[1].joinpath("tmux_visor.py").is_file())

    def test_parses_active_panes_into_sessions(self):
        output = (
            "build\t1\tapi\t%4\t0\t1\n"
            "build\t1\tapi\t%5\t1\t1\n"
            "review\t0\tshell\t%9\t1\t0\n"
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

    def test_load_preview_requests_the_selected_pane_tail(self):
        calls = []

        def run(command):
            calls.append(command)
            return "one\ntwo\n"

        preview = tmux_visor.load_preview("%7", run)

        self.assertEqual(calls, [["tmux", "capture-pane", "-p", "-t", "%7", "-S", "-15"]])
        self.assertEqual(preview, ["one", "two"])

    def test_attach_command_targets_the_session_name(self):
        session = tmux_visor.Session("work agent", "0", "shell", "%2", False)

        self.assertEqual(tmux_visor.attach_command(session), ["tmux", "attach-session", "-t", "work agent"])

    def test_session_label_includes_attachment_and_location(self):
        session = tmux_visor.Session("build", "1", "api", "%5", True)

        self.assertEqual(tmux_visor.session_label(session), "* build  1:api")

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
            (palette.title, palette.selected, palette.attached, palette.hint, palette.error),
            (1, 2, 3, 4, 5),
        )


if __name__ == "__main__":
    unittest.main()
