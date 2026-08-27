# tmux visor design

`tv` is a dependency-free Python terminal dashboard for tmux sessions.

- Collect session, window, and active-pane metadata through tmux commands.
- Refresh once per second and display a compact session list plus a tail preview
  of the selected active pane.
- Arrow keys or `j`/`k` select a session; `r` refreshes; `q` quits.
- Enter exits the dashboard and attaches to the selected tmux session.
- It reports a clear empty-state or tmux error instead of crashing.

The source is versioned in this repository. A small shell launcher installed as
`~/.local/bin/tv` runs the project module, allowing source changes to take
effect without copying Python code on every install.
