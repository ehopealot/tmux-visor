#!/usr/bin/env python3
"""Interactive terminal dashboard for tmux sessions."""

from __future__ import annotations

import curses
from dataclasses import dataclass
import re
import subprocess
from typing import Callable, Literal


PANE_FORMAT = "#{session_name}\t#{window_index}\t#{window_name}\t#{pane_id}\t#{pane_active}\t#{session_attached}"
REFRESH_MS = 1_000
ANSI_COLOR_PAIR_START = 10
SGR_PATTERN = re.compile(r"\x1b\[([0-9;]*)m")


@dataclass(frozen=True)
class Palette:
    """Curses color-pair identifiers, or zero for monochrome terminals."""

    title: int
    selected: int
    attached: int
    hint: int
    error: int
    preview_user: int
    preview_assistant: int


def palette_for_colors(colors_available: bool) -> Palette:
    """Choose stable semantic pair identifiers with a monochrome fallback."""
    if not colors_available:
        return Palette(0, 0, 0, 0, 0, 0, 0)
    return Palette(1, 2, 3, 4, 5, 6, 7)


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
        curses.init_pair(palette.preview_user, curses.COLOR_CYAN, -1)
        curses.init_pair(palette.preview_assistant, curses.COLOR_MAGENTA, -1)
        for offset, color in enumerate(
            (
                curses.COLOR_BLACK,
                curses.COLOR_RED,
                curses.COLOR_GREEN,
                curses.COLOR_YELLOW,
                curses.COLOR_BLUE,
                curses.COLOR_MAGENTA,
                curses.COLOR_CYAN,
                curses.COLOR_WHITE,
            )
        ):
            curses.init_pair(ANSI_COLOR_PAIR_START + offset, color, -1)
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


@dataclass(frozen=True)
class NewSession:
    """A request to create and attach to a named tmux session."""

    name: str


DashboardAction = Session | NewSession | None


def load_sessions(run: Callable[[list[str]], str]) -> list[Session]:
    """Return the active pane for every tmux session."""
    return parse_active_panes(run(["tmux", "list-panes", "-a", "-F", PANE_FORMAT]))


def session_label(session: Session, selected: bool = False) -> str:
    """Format a compact label for the session list."""
    marker = "*" if selected else " "
    return f"{marker} {session.name}  {session.window_index}:{session.window_name}"


def attach_command(session: Session) -> list[str]:
    """Build the command used after selecting a session."""
    return ["tmux", "attach-session", "-t", session.name]


def new_session_command(name: str) -> list[str]:
    """Build the command used to start a named session."""
    return ["tmux", "new-session", "-s", name]


def load_preview(pane_id: str, run: Callable[[list[str]], str]) -> list[str]:
    """Capture the most recent content of a pane, preserving SGR color escapes."""
    return run(["tmux", "capture-pane", "-p", "-e", "-t", pane_id, "-S", "-15"]).splitlines()


PreviewRole = Literal["user", "assistant"]


def strip_sgr(line: str) -> str:
    """Remove ANSI SGR escape sequences from captured terminal text."""
    return SGR_PATTERN.sub("", line)


def role_header(line: str) -> PreviewRole | None:
    """Return the Pi transcript role named by a header-like preview line."""
    normalized = strip_sgr(line).strip().lower().strip("╭╮╰╯─━═│┃▌▍▎▏>:- ")
    words = normalized.replace(":", " ").replace("-", " ").split()
    if not words:
        return None
    if words[0] == "user":
        return "user"
    if words[0] == "assistant":
        return "assistant"
    return None


def preview_roles(lines: list[str]) -> list[PreviewRole | None]:
    """Classify preview lines into user/assistant blocks when role headers are visible."""
    current: PreviewRole | None = None
    roles: list[PreviewRole | None] = []
    for line in lines:
        current = role_header(line) or current
        roles.append(current)
    return roles


def parse_active_panes(output: str) -> list[Session]:
    """Parse `tmux list-panes -a` output and retain active panes only."""
    sessions = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) != 6 or parts[4] != "1":
            continue
        name, window_index, window_name, pane_id, _, attached = parts
        sessions.append(Session(name, window_index, window_name, pane_id, attached != "0"))
    return sorted(sessions, key=lambda session: session.name.lower())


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


def ansi_segments(line: str, base_style: int, colors_available: bool) -> list[tuple[str, int]]:
    """Split a line into printable chunks with curses attributes from ANSI SGR color codes."""
    segments: list[tuple[str, int]] = []
    style = base_style
    position = 0
    for match in SGR_PATTERN.finditer(line):
        if match.start() > position:
            segments.append((line[position : match.start()], style))
        codes = [0] if match.group(1) == "" else [int(code or 0) for code in match.group(1).split(";")]
        if 0 in codes or 39 in codes:
            style = base_style
        if colors_available:
            for code in codes:
                if 30 <= code <= 37:
                    style = curses.color_pair(ANSI_COLOR_PAIR_START + code - 30)
                elif 90 <= code <= 97:
                    style = curses.A_BOLD | curses.color_pair(ANSI_COLOR_PAIR_START + code - 90)
        position = match.end()
    if position < len(line):
        segments.append((line[position:], style))
    return [(text, style) for text, style in segments if text]


def add_ansi_line(screen: curses.window, row: int, text: str, width: int, base_style: int, colors_available: bool) -> None:
    """Draw one clipped line, interpreting ANSI SGR colors when present."""
    if row < 0 or width <= 0:
        return
    column = 0
    remaining = max(width - 1, 0)
    try:
        for segment, style in ansi_segments(text, base_style, colors_available):
            if remaining <= 0:
                break
            screen.addnstr(row, column, segment, remaining, style)
            written = min(len(segment), remaining)
            column += written
            remaining -= written
    except curses.error:
        pass


def prompt_session_name(screen: curses.window, palette: Palette) -> str | None:
    """Prompt for a new tmux session name on the bottom line."""
    height, width = screen.getmaxyx()
    prompt = "New session name: "
    row = max(0, height - 1)
    try:
        screen.move(row, 0)
        screen.clrtoeol()
        add_line(screen, row, prompt, width, curses.A_BOLD | color_attribute(palette.hint))
        screen.refresh()
        curses.curs_set(1)
        curses.echo()
        screen.timeout(-1)
        raw_name = screen.getstr(row, min(len(prompt), max(width - 1, 0)), max(width - len(prompt) - 1, 1))
    except curses.error:
        return None
    finally:
        curses.noecho()
        curses.curs_set(0)
        screen.timeout(REFRESH_MS)
    name = raw_name.decode(errors="ignore").strip()
    return name or None


def dashboard(screen: curses.window, initial_selected_name: str | None = None) -> DashboardAction:
    """Run the dashboard, returning the action chosen by the user."""
    curses.curs_set(0)
    palette = initialize_palette()
    screen.keypad(True)
    screen.timeout(REFRESH_MS)
    selected = 0
    sessions: list[Session] = []
    selected_name = initial_selected_name
    error = ""

    while True:
        if sessions and selected < len(sessions):
            selected_name = sessions[selected].name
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
            "↑/↓ or j/k: select   Enter: attach   n: new session   r: refresh   q: quit",
            width,
            curses.A_DIM | color_attribute(palette.hint),
        )

        if error:
            add_line(screen, 3, f"tmux: {error}", width, curses.A_BOLD | color_attribute(palette.error))
        elif not sessions:
            add_line(screen, 3, "No tmux sessions found.", width)
        else:
            list_limit = max(1, min(len(sessions), height // 2 - 2))
            list_start = min(max(0, selected - list_limit + 1), max(len(sessions) - list_limit, 0))
            visible_sessions = sessions[list_start : list_start + list_limit]
            for offset, session in enumerate(visible_sessions):
                index = list_start + offset
                if index == selected:
                    style = curses.A_BOLD | color_attribute(palette.selected)
                elif session.attached:
                    style = color_attribute(palette.attached)
                else:
                    style = 0
                add_line(screen, 3 + offset, session_label(session, selected=index == selected), width, style)
            preview_start = 4 + list_limit
            add_line(
                screen,
                preview_start,
                f"Preview: {sessions[selected].name}",
                width,
                curses.A_BOLD | color_attribute(palette.title),
            )
            visible_preview = preview[: max(0, height - preview_start - 1)]
            colors_available = any(vars(palette).values())
            for offset, (line, role) in enumerate(zip(visible_preview, preview_roles(visible_preview))):
                if role == "user":
                    style = color_attribute(palette.preview_user)
                elif role == "assistant":
                    style = color_attribute(palette.preview_assistant)
                else:
                    style = 0
                add_ansi_line(screen, preview_start + 1 + offset, line, width, style, colors_available)

        screen.refresh()
        key = screen.getch()
        if key in (ord("q"), 27):
            return None
        if key in (curses.KEY_UP, ord("k")) and sessions:
            selected = max(0, selected - 1)
        elif key in (curses.KEY_DOWN, ord("j")) and sessions:
            selected = min(len(sessions) - 1, selected + 1)
        elif key == ord("n"):
            name = prompt_session_name(screen, palette)
            if name:
                return NewSession(name)
        elif key in (curses.KEY_ENTER, 10, 13) and sessions:
            return sessions[selected]
        # Timeout and r both cause the next loop to reload tmux state.


def main() -> int:
    """Start the visor, attaching to selected sessions until the user quits."""
    last_selected_name: str | None = None
    while True:
        action = curses.wrapper(dashboard, last_selected_name)
        if not action:
            return 0
        last_selected_name = action.name
        if isinstance(action, NewSession):
            subprocess.run(new_session_command(action.name))
        else:
            subprocess.run(attach_command(action), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    raise SystemExit(main())
