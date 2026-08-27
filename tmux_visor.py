#!/usr/bin/env python3
"""Interactive terminal dashboard for tmux sessions."""

from __future__ import annotations

import curses
from dataclasses import dataclass
import os
import subprocess
from typing import Callable


PANE_FORMAT = "#{session_name}\t#{window_index}\t#{window_name}\t#{pane_id}\t#{pane_active}\t#{session_attached}"
REFRESH_MS = 1_000


@dataclass(frozen=True)
class Palette:
    """Curses color-pair identifiers, or zero for monochrome terminals."""

    title: int
    selected: int
    attached: int
    hint: int
    error: int


def palette_for_colors(colors_available: bool) -> Palette:
    """Choose stable semantic pair identifiers with a monochrome fallback."""
    if not colors_available:
        return Palette(0, 0, 0, 0, 0)
    return Palette(1, 2, 3, 4, 5)


def initialize_palette() -> Palette:
    """Configure the subtle dashboard palette if the terminal supports color."""
    palette = palette_for_colors(curses.has_colors())
    if not any(vars(palette).values()):
        return palette
    try:
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(palette.title, curses.COLOR_CYAN, -1)
        curses.init_pair(palette.selected, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(palette.attached, curses.COLOR_GREEN, -1)
        curses.init_pair(palette.hint, curses.COLOR_YELLOW, -1)
        curses.init_pair(palette.error, curses.COLOR_RED, -1)
    except curses.error:
        return palette_for_colors(False)
    return palette


def color_attribute(pair: int) -> int:
    """Translate an optional pair identifier into a curses text attribute."""
    return curses.color_pair(pair) if pair else 0


@dataclass(frozen=True)
class Session:
    """A tmux session represented by its active pane."""

    name: str
    window_index: str
    window_name: str
    pane_id: str
    attached: bool


def load_sessions(run: Callable[[list[str]], str]) -> list[Session]:
    """Return the active pane for every tmux session."""
    return parse_active_panes(run(["tmux", "list-panes", "-a", "-F", PANE_FORMAT]))


def session_label(session: Session) -> str:
    """Format a compact label for the session list."""
    marker = "*" if session.attached else " "
    return f"{marker} {session.name}  {session.window_index}:{session.window_name}"


def attach_command(session: Session) -> list[str]:
    """Build the command used after selecting a session."""
    return ["tmux", "attach-session", "-t", session.name]


def load_preview(pane_id: str, run: Callable[[list[str]], str]) -> list[str]:
    """Capture the most recent content of a pane."""
    return run(["tmux", "capture-pane", "-p", "-t", pane_id, "-S", "-15"]).splitlines()


def parse_active_panes(output: str) -> list[Session]:
    """Parse `tmux list-panes -a` output and retain active panes only."""
    sessions = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) != 6 or parts[4] != "1":
            continue
        name, window_index, window_name, pane_id, _, attached = parts
        sessions.append(Session(name, window_index, window_name, pane_id, attached != "0"))
    return sessions


def run_tmux(command: list[str]) -> str:
    """Run tmux and turn its diagnostic into a user-visible error."""
    try:
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT)
    except FileNotFoundError as error:
        raise RuntimeError("tmux is not installed or is not on PATH") from error
    except subprocess.CalledProcessError as error:
        message = error.output.strip() or "tmux command failed"
        raise RuntimeError(message) from error


def add_line(screen: curses.window, row: int, text: str, width: int, style: int = 0) -> None:
    """Draw one clipped line without allowing curses to wrap it."""
    if row < 0 or width <= 0:
        return
    try:
        screen.addnstr(row, 0, text, max(width - 1, 0), style)
    except curses.error:
        pass


def dashboard(screen: curses.window) -> Session | None:
    """Run the dashboard, returning the session chosen for attachment."""
    curses.curs_set(0)
    palette = initialize_palette()
    screen.keypad(True)
    screen.timeout(REFRESH_MS)
    selected = 0
    sessions: list[Session] = []
    error = ""

    while True:
        selected_name = sessions[selected].name if sessions and selected < len(sessions) else None
        try:
            sessions = load_sessions(run_tmux)
            error = ""
            if selected_name:
                selected = next((i for i, item in enumerate(sessions) if item.name == selected_name), selected)
            selected = min(selected, max(len(sessions) - 1, 0))
            preview = load_preview(sessions[selected].pane_id, run_tmux) if sessions else []
        except RuntimeError as exc:
            sessions, preview, error = [], [], str(exc)

        screen.erase()
        height, width = screen.getmaxyx()
        add_line(screen, 0, "tv — tmux visor", width, curses.A_BOLD | color_attribute(palette.title))
        add_line(
            screen,
            1,
            "↑/↓ or j/k: select   Enter: attach   r: refresh   q: quit",
            width,
            curses.A_DIM | color_attribute(palette.hint),
        )

        if error:
            add_line(screen, 3, f"tmux: {error}", width, curses.A_BOLD | color_attribute(palette.error))
        elif not sessions:
            add_line(screen, 3, "No tmux sessions found.", width)
        else:
            list_limit = max(1, min(len(sessions), height // 2 - 2))
            for index, session in enumerate(sessions[:list_limit]):
                if index == selected:
                    style = curses.A_BOLD | color_attribute(palette.selected)
                elif session.attached:
                    style = color_attribute(palette.attached)
                else:
                    style = 0
                add_line(screen, 3 + index, session_label(session), width, style)
            preview_start = 4 + list_limit
            add_line(
                screen,
                preview_start,
                f"Preview: {sessions[selected].name}",
                width,
                curses.A_BOLD | color_attribute(palette.title),
            )
            for offset, line in enumerate(preview[: max(0, height - preview_start - 1)]):
                add_line(screen, preview_start + 1 + offset, line, width)

        screen.refresh()
        key = screen.getch()
        if key in (ord("q"), 27):
            return None
        if key in (curses.KEY_UP, ord("k")) and sessions:
            selected = max(0, selected - 1)
        elif key in (curses.KEY_DOWN, ord("j")) and sessions:
            selected = min(len(sessions) - 1, selected + 1)
        elif key in (curses.KEY_ENTER, 10, 13) and sessions:
            return sessions[selected]
        # Timeout and r both cause the next loop to reload tmux state.


def main() -> int:
    """Start the visor, then replace it with tmux if a session was selected."""
    session = curses.wrapper(dashboard)
    if session:
        os.execvp("tmux", attach_command(session))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
