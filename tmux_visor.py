#!/usr/bin/env python3
"""Interactive terminal dashboard for tmux sessions.

Layout: a scrolling session list on the left, live preview columns on the
right. Every visible session gets its own live pane tail; the selected
session is highlighted across the list and its preview column.
"""

from __future__ import annotations

import curses
from dataclasses import dataclass
import locale
import re
import socket
import subprocess
from typing import Callable, Literal


WAITING_OPTION = "@tmux_visor_waiting"
PANE_FORMAT = "#{session_name}\t#{window_index}\t#{window_name}\t#{pane_id}\t#{pane_active}\t#{session_attached}\t#{@tmux_visor_waiting}"
REFRESH_MS = 400
ANSI_COLOR_PAIR_START = 10
MIN_PREVIEW_WIDTH = 24
SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧▌▀"
SGR_PATTERN = re.compile(r"\x1b\[([0-9;]*)m")
NON_SGR_ESCAPE_PATTERN = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-9;?]*[A-LN-Za-ln-z])")


@dataclass(frozen=True)
class Palette:
    """Curses color-pair identifiers, or zero for monochrome terminals."""

    title: int
    selected: int
    attached: int
    hint: int
    error: int
    dim: int
    preview_user: int
    preview_assistant: int
    waiting: int


def palette_for_colors(colors_available: bool) -> Palette:
    """Choose stable semantic pair identifiers with a monochrome fallback."""
    if not colors_available:
        return Palette(0, 0, 0, 0, 0, 0, 0, 0, 0)
    return Palette(1, 2, 3, 4, 5, 6, 7, 8, 9)


def initialize_palette() -> Palette:
    """Configure the dashboard palette, upgrading to 256 colors when available."""
    palette = palette_for_colors(curses.has_colors())
    if not any(vars(palette).values()):
        return palette
    try:
        curses.start_color()
        curses.use_default_colors()
        wide = curses.COLORS >= 256
        if wide:
            colors = dict(title=75, selected=231, selected_bg=25, attached=114,
                          hint=245, error=203, dim=240, preview_user=81, preview_assistant=176,
                          waiting=39)
        else:
            colors = dict(title=curses.COLOR_CYAN, selected=curses.COLOR_WHITE, selected_bg=curses.COLOR_BLUE,
                          attached=curses.COLOR_GREEN, hint=curses.COLOR_YELLOW, error=curses.COLOR_RED,
                          dim=curses.COLOR_WHITE, preview_user=curses.COLOR_CYAN,
                          preview_assistant=curses.COLOR_MAGENTA, waiting=curses.COLOR_BLUE)
        curses.init_pair(palette.title, colors["title"], -1)
        curses.init_pair(palette.selected, colors["selected"], colors["selected_bg"])
        curses.init_pair(palette.attached, colors["attached"], -1)
        curses.init_pair(palette.hint, colors["hint"], -1)
        curses.init_pair(palette.error, colors["error"], -1)
        curses.init_pair(palette.dim, colors["dim"], -1)
        curses.init_pair(palette.preview_user, colors["preview_user"], -1)
        curses.init_pair(palette.preview_assistant, colors["preview_assistant"], -1)
        curses.init_pair(palette.waiting, colors["waiting"], -1)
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
    waiting: bool = False


@dataclass(frozen=True)
class NewSession:
    """A request to create and attach to a named tmux session."""

    name: str


@dataclass(frozen=True)
class KillSession:
    """A confirmed request to terminate a named tmux session."""

    name: str


DashboardAction = Session | NewSession | KillSession | None


def load_sessions(run: Callable[[list[str]], str]) -> list[Session]:
    """Return the active pane for every tmux session."""
    return parse_active_panes(run(["tmux", "list-panes", "-a", "-F", PANE_FORMAT]))


def session_row(session: Session, selected: bool) -> str:
    """Format the left-aligned part of a session-list row."""
    marker = "▸ " if selected else "  "
    dot = "●" if session.attached else "○"
    return f"{marker}{dot} {session.name}"


def session_window_label(session: Session) -> str:
    """Format the right-aligned window location for a session-list row."""
    return f"{session.window_index}:{session.window_name}"


def session_label(session: Session, selected: bool = False) -> str:
    """Format a compact single-line label for a session."""
    return f"{session_row(session, selected)}  {session_window_label(session)}"


def attach_command(session: Session) -> list[str]:
    """Build the command used after selecting a session."""
    return ["tmux", "attach-session", "-t", session.name]


def new_session_command(name: str) -> list[str]:
    """Build the command used to start a named session."""
    return ["tmux", "new-session", "-s", name]


def kill_session_command(session: Session | KillSession) -> list[str]:
    """Build the command used to terminate a selected session."""
    return ["tmux", "kill-session", "-t", session.name]


def clear_waiting_command(session: Session) -> list[str]:
    """Build the command used to clear a session's waiting state."""
    return ["tmux", "set-option", "-u", "-t", session.name, WAITING_OPTION]


def load_preview(pane_id: str, run: Callable[[list[str]], str], lines: int, offset: int = 0) -> list[str]:
    """Capture pane tail content, preserving SGR color escapes.

    ``offset`` freezes the window that many lines above the live bottom.
    """
    captured = run(
        ["tmux", "capture-pane", "-p", "-e", "-J", "-t", pane_id, "-S", str(-(lines + offset + 2))]
    ).splitlines()
    if offset > 0:
        return captured[-(lines + offset) : -offset or None]
    return captured[-lines:] if lines > 0 else []


PreviewRole = Literal["user", "assistant"]


def strip_sgr(line: str) -> str:
    """Remove ANSI escape sequences from captured terminal text."""
    return NON_SGR_ESCAPE_PATTERN.sub("", SGR_PATTERN.sub("", line))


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
        if len(parts) != 7 or parts[4] != "1":
            continue
        name, window_index, window_name, pane_id, _, attached, waiting = parts
        sessions.append(Session(name, window_index, window_name, pane_id, attached != "0", waiting == "1"))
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


def add_text(screen: curses.window, row: int, col: int, text: str, limit: int, style: int = 0) -> None:
    """Draw one clipped string starting at ``col`` without wrapping."""
    if row < 0 or limit <= 0 or not text:
        return
    try:
        screen.addnstr(row, col, text, limit, style)
    except curses.error:
        pass


def add_line(screen: curses.window, row: int, text: str, width: int, style: int = 0) -> None:
    """Draw one clipped line without allowing curses to wrap it."""
    add_text(screen, row, 0, text, max(width - 1, 0), style)


def ansi_segments(line: str, base_style: int, colors_available: bool) -> list[tuple[str, int]]:
    """Split a line into printable chunks with curses attributes from ANSI SGR color codes."""
    segments: list[tuple[str, int]] = []
    style = base_style
    line = NON_SGR_ESCAPE_PATTERN.sub("", line)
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


def add_ansi_line(
    screen: curses.window,
    row: int,
    col: int,
    text: str,
    limit: int,
    base_style: int,
    colors_available: bool,
) -> None:
    """Draw one clipped line, interpreting ANSI SGR colors when present."""
    if row < 0 or limit <= 0:
        return
    column = col
    remaining = limit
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


def compute_columns(session_count: int, available_width: int) -> tuple[int, int]:
    """Return (count, width) of preview columns that fit the available width."""
    if session_count <= 0 or available_width < MIN_PREVIEW_WIDTH:
        return (0, 0)
    count = max(1, min(session_count, available_width // MIN_PREVIEW_WIDTH))
    width = (available_width - (count - 1)) // count
    return (count, width)


def clamp_window(start: int, selected: int, window_size: int, total: int) -> int:
    """Scroll a window so ``selected`` stays visible with minimal movement."""
    window_size = max(1, window_size)
    if total <= window_size:
        return 0
    return min(max(start, selected - window_size + 1), min(selected, total - window_size))


def confirm_kill_session(screen: curses.window, palette: Palette, name: str) -> bool:
    """Ask whether to terminate a session; Enter accepts the default Yes."""
    return confirm_action(screen, palette, f'Kill session "{name}"? (Y/n) ')


def request_pi_reload() -> str:
    server = run_tmux(['tmux', 'display-message', '-p', '#{pid}']).strip()
    count = failed = 0
    for path in (Path.home() / '.pi/tv').glob(f'{server}-*.sock'):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(0.2)
            try:
                client.connect(str(path))
            except (ConnectionRefusedError, FileNotFoundError):
                try:
                    path.unlink(missing_ok=True)  # stale listener after a crash
                except OSError:
                    failed += 1
            except OSError:
                failed += 1
            else:
                count += 1
    if failed:
        return f'Reload requested: {count} Pi, {failed} failed'
    return f'Reload requested: {count} Pi' if count else 'No listeners: run /reload in Pi first'


def confirm_action(screen: curses.window, palette: Palette, prompt: str) -> bool:
    height, width = screen.getmaxyx()
    screen.move(height - 1, 0)
    screen.clrtoeol()
    add_text(screen, height - 1, 0, prompt, width - 1, curses.A_BOLD | color_attribute(palette.error))
    screen.refresh()
    return screen.getch() in (curses.KEY_ENTER, 10, 13, ord("y"), ord("Y"))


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


def draw_header(screen: curses.window, palette: Palette, width: int, stats: str) -> None:
    """Draw the title line and its rule."""
    add_text(screen, 0, 0, "tv · tmux visor", width - 1, curses.A_BOLD | color_attribute(palette.title))
    if stats:
        add_text(screen, 0, max(0, width - len(stats) - 2), stats, len(stats), color_attribute(palette.hint))
    add_text(screen, 1, 0, "─" * max(width - 1, 0), width - 1, color_attribute(palette.dim))


def draw_status_bar(
    screen: curses.window,
    palette: Palette,
    width: int,
    row: int,
    hints: str,
    state: str,
) -> None:
    """Draw the key hints and a right-aligned live indicator."""
    add_text(screen, row, 0, hints, width - 1, curses.A_DIM | color_attribute(palette.hint))
    if state:
        style = color_attribute(palette.attached)
        add_text(screen, row, max(0, width - len(state) - 2), state, len(state), style)


def draw_session_list(
    screen: curses.window,
    palette: Palette,
    sessions: list[Session],
    selected: int,
    row_top: int,
    row_bottom: int,
    width: int,
    list_start: int,
    blink_on: bool = False,
) -> None:
    """Draw the scrolling session list into its column."""
    rows = max(0, row_bottom - row_top + 1)
    if rows <= 0:
        return
    top, bottom = row_top, row_bottom
    if list_start > 0 and rows > 2:
        add_text(screen, top, 0, f"↑ {list_start} more", width, curses.A_DIM | color_attribute(palette.dim))
        top += 1
    end = list_start + rows
    if end < len(sessions) and rows > 2:
        add_text(screen, bottom, 0, f"↓ {len(sessions) - end} more", width, curses.A_DIM | color_attribute(palette.dim))
        bottom -= 1
    visible = sessions[list_start : bottom - top + 1 + list_start]
    for offset, session in enumerate(visible):
        index = list_start + offset
        row = top + offset
        is_selected = index == selected
        if is_selected:
            style = (
                color_attribute(palette.waiting)
                if session.waiting and blink_on
                else curses.A_REVERSE if not palette.selected else curses.A_BOLD | color_attribute(palette.selected)
            )
            add_text(screen, row, 0, session_row(session, True).ljust(width - 1)[: width - 1], width - 1, style)
            label = session_window_label(session)
            add_text(screen, row, max(0, width - len(label) - 1), label, len(label), style)
        elif session.waiting and blink_on:
            style = color_attribute(palette.waiting)
            add_text(screen, row, 0, session_row(session, False).ljust(width - 1)[: width - 1], width - 1, style)
            label = session_window_label(session)
            add_text(screen, row, max(0, width - len(label) - 1), label, len(label), style)
        else:
            add_text(screen, row, 0, session_row(session, False), width, color_attribute(palette.hint))
            dot_style = color_attribute(palette.attached) if session.attached else color_attribute(palette.dim)
            add_text(screen, row, 3, "●" if session.attached else "○", 1, dot_style)
            label = session_window_label(session)
            add_text(screen, row, max(0, width - len(label) - 1), label, len(label), curses.A_DIM | color_attribute(palette.dim))


def draw_preview_column(
    screen: curses.window,
    palette: Palette,
    session: Session,
    is_selected: bool,
    col: int,
    width: int,
    row_header: int,
    row_text_top: int,
    row_bottom: int,
    lines: list[str],
    offset: int,
    blink_on: bool = False,
) -> None:
    """Draw one live preview column: header bar, rule, and tail-anchored text."""
    header = session.name
    if offset > 0:
        header += f" ↑{offset}"
    selected_border = is_selected and width >= 3 and row_bottom > row_header
    waiting_border = session.waiting and blink_on and not is_selected and width >= 3 and row_bottom > row_header
    if selected_border or waiting_border:
        if selected_border:
            style = curses.A_REVERSE if not palette.selected else curses.A_BOLD | color_attribute(palette.selected)
            title = f" ▸ {header} "[: width - 2]
        else:
            style = color_attribute(palette.waiting)
            title = f" {header} "[: width - 2]
        top = f"╭{title}{'─' * max(0, width - len(title) - 2)}╮"
        add_text(screen, row_header, col, top, width, style)
        for row in range(row_header + 1, row_bottom):
            add_text(screen, row, col, "│", 1, style)
            add_text(screen, row, col + width - 1, "│", 1, style)
        add_text(screen, row_bottom, col, f"╰{'─' * (width - 2)}╯", width, style)
        row_text_top, text_col, text_width, text_bottom = row_header + 1, col + 1, width - 2, row_bottom - 1
    else:
        if is_selected:
            style = curses.A_REVERSE if not palette.selected else curses.A_BOLD | color_attribute(palette.selected)
            add_text(screen, row_header, col, f" ▸ {header} ".ljust(width)[:width], width, style)
            add_text(screen, row_header + 1, col, "═" * width, width, color_attribute(palette.title))
        else:
            header_style = color_attribute(palette.attached) if session.attached else color_attribute(palette.hint)
            add_text(screen, row_header, col, f" {header} "[:width], width, header_style)
            add_text(screen, row_header + 1, col, "─" * width, width, color_attribute(palette.dim))
        text_col, text_width, text_bottom = col, width, row_bottom

    rows = max(0, text_bottom - row_text_top + 1)
    if rows <= 0:
        return
    lines = [line.expandtabs(4).rstrip() for line in lines[-rows:]]
    colors_available = any(vars(palette).values())
    row = text_bottom - (len(lines) - 1)
    roles = preview_roles(lines) if is_selected else [None] * len(lines)
    for line, role in zip(lines, roles):
        if is_selected:
            if role == "user":
                base = color_attribute(palette.preview_user)
            elif role == "assistant":
                base = color_attribute(palette.preview_assistant)
            else:
                base = 0
            add_ansi_line(screen, row, text_col, line, text_width, base, colors_available)
        else:
            add_text(screen, row, text_col, strip_sgr(line), text_width, curses.A_DIM | color_attribute(palette.dim))
        row += 1


def dashboard(screen: curses.window, initial_selected_name: str | None = None) -> DashboardAction:
    """Run the dashboard, returning the action chosen by the user."""
    curses.curs_set(0)
    palette = initialize_palette()
    screen.keypad(True)
    screen.timeout(REFRESH_MS)
    selected = 0
    list_start = 0
    column_start = 0
    spin = 0
    scroll_offsets: dict[str, int] = {}
    sessions: list[Session] = []
    selected_name = initial_selected_name
    error = ""
    error_held = False
    notice = ''
    reload_sessions = True

    def drain_keys(first: int) -> list[int]:
        if first == -1:
            return []
        keys = [first]
        try:
            screen.nodelay(True)
            while True:
                extra = screen.getch()
                if extra == -1:
                    break
                keys.append(extra)
            screen.nodelay(False)
            screen.timeout(REFRESH_MS)
        except AttributeError:
            pass
        return keys

    while True:
        if reload_sessions:
            if sessions and selected < len(sessions):
                selected_name = sessions[selected].name
            try:
                sessions = load_sessions(run_tmux)
                if not error_held:
                    error = ""
                if selected_name:
                    selected = next((i for i, item in enumerate(sessions) if item.name == selected_name), selected)
                selected = min(selected, max(len(sessions) - 1, 0))
            except RuntimeError as exc:
                sessions, error = [], str(exc)

        screen.erase()
        height, width = screen.getmaxyx()
        body_top, body_bottom = 2, max(2, height - 2)
        attached_count = sum(1 for session in sessions if session.attached)
        blink_on = spin % 2 == 0
        stats = f"{len(sessions)} sessions · {attached_count} attached · {SPINNER_FRAMES[spin % len(SPINNER_FRAMES)]} live"
        draw_header(screen, palette, width, stats)

        if error:
            add_line(screen, body_top, f"tmux: {error}", width, curses.A_BOLD | color_attribute(palette.error))
        elif not sessions:
            message = "No tmux sessions — press n to create one"
            add_line(screen, body_top, message.center(max(width - 1, 0)), width, color_attribute(palette.hint))
        else:
            list_width = min(max(22, max(len(session.name) for session in sessions) + 12), max(22, width // 3))
            rows = max(1, body_bottom - body_top + 1)
            list_start = clamp_window(list_start, selected, rows, len(sessions))
            draw_session_list(screen, palette, sessions, selected, body_top, body_bottom, list_width, list_start, blink_on)
            for row in range(body_top, body_bottom + 1):
                add_text(screen, row, list_width, "│", 1, color_attribute(palette.dim))

            preview_x = list_width + 2
            available = max(0, width - preview_x - 1)
            columns, column_width = compute_columns(len(sessions), available)
            column_start = clamp_window(column_start, selected, columns, len(sessions))
            preview_rows = max(1, body_bottom - body_top - 1)
            offset = scroll_offsets.get(sessions[selected].name, 0)
            for position in range(columns):
                index = column_start + position
                if index >= len(sessions):
                    break
                session = sessions[index]
                col = preview_x + position * (column_width + 1)
                is_selected = index == selected
                try:
                    lines = load_preview(
                        session.pane_id, run_tmux, preview_rows + 2, offset if is_selected else 0
                    )
                except RuntimeError:
                    lines = ["(pane exited)"]
                draw_preview_column(
                    screen, palette, session, is_selected, col, column_width,
                    body_top, body_top + 2, body_bottom, lines, offset if is_selected else 0, blink_on,
                )

        state = ""
        if sessions:
            state = f"{selected + 1}/{len(sessions)}"
            if scroll_offsets.get(sessions[selected].name, 0) > 0:
                state += " · ↑ scrolled (L = live)"
            else:
                state += " · live"
        draw_status_bar(
            screen, palette, width, height - 1,
            "←/→ ↑/↓ j select · ↵ attach · n new · k kill · R reload Pi · PgUp/[ ] scroll · L live · g/G ends · r refresh · q quit",
            notice or state,
        )

        screen.refresh()
        spin += 1
        reload_sessions = True
        keys = drain_keys(screen.getch())
        if keys:
            notice = ''
            error_held = False
        for key in keys:
            if key in (ord("q"), 27):
                return None
            if key in (curses.KEY_UP, curses.KEY_LEFT) and sessions:
                selected = max(0, selected - 1)
            elif key in (curses.KEY_DOWN, curses.KEY_RIGHT, ord("j")) and sessions:
                selected = min(len(sessions) - 1, selected + 1)
            elif key in (curses.KEY_HOME, ord("g")) and sessions:
                selected = 0
            elif key in (curses.KEY_END, ord("G")) and sessions:
                selected = len(sessions) - 1
            elif key in (curses.KEY_PPAGE, ord("[")) and sessions:
                name = sessions[selected].name
                scroll_offsets[name] = scroll_offsets.get(name, 0) + max(1, (height - 6) // 2)
            elif key in (curses.KEY_NPAGE, ord("]")) and sessions:
                name = sessions[selected].name
                next_offset = scroll_offsets.get(name, 0) - max(1, (height - 6) // 2)
                scroll_offsets[name] = max(0, next_offset)
            elif key in (ord("L"), ord("l")) and sessions:
                scroll_offsets[sessions[selected].name] = 0
            elif key == ord('R') and sessions:
                if confirm_action(screen, palette, 'Reload all Pi sessions when idle? (Y/n) '):
                    try:
                        notice = request_pi_reload()
                    except (OSError, RuntimeError) as exc:
                        notice = str(exc)
                break
            elif key == ord("n"):
                name = prompt_session_name(screen, palette)
                if name:
                    return NewSession(name)
            elif key == ord("k") and sessions:
                session = sessions[selected]
                if confirm_kill_session(screen, palette, session.name):
                    return KillSession(session.name)
            elif key in (curses.KEY_ENTER, 10, 13) and sessions:
                session = sessions[selected]
                if session.waiting:
                    try:
                        run_tmux(clear_waiting_command(session))
                    except RuntimeError as exc:
                        error = str(exc)
                        error_held = True
                        reload_sessions = False
                        break
                return session
            # Timeout and r both cause the next loop to reload tmux state.


def main() -> int:
    """Start the visor, attaching to selected sessions until the user quits."""
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    last_selected_name: str | None = None
    while True:
        action = curses.wrapper(dashboard, last_selected_name)
        if not action:
            return 0
        last_selected_name = action.name
        if isinstance(action, NewSession):
            subprocess.run(new_session_command(action.name))
        elif isinstance(action, KillSession):
            subprocess.run(kill_session_command(action))
        else:
            subprocess.run(attach_command(action), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    raise SystemExit(main())
