# tmux visor (`tv`)

A dependency-free terminal dashboard for active tmux sessions. It shows a
selectable session list and a live tail preview of each active pane.

## Install

```sh
cd ~/tmux-visor
./install.sh
```

Ensure `~/.local/bin` is on `PATH`, then launch it with:

```sh
tv
```

## Keys

- `Up`/`Down` or `j`/`k`: select a session
- `Enter`: attach to the selected session; detach from tmux to return to the visor
- `r`: refresh immediately
- `R`: confirm a reload of all listening Pi sessions on this tmux server, including hidden panes. Busy sessions reload after settling. The count shows requests, not completions.
- `q` or `Esc`: quit

Sessions are listed alphabetically. An asterisk marks the currently selected session.

## Pi reload setup

Run `./install.sh`, then run `/reload` once in each already-open Pi session to load the listener. New interactive sessions load it automatically. The listener uses a private Unix socket under `~/.pi/tv` and Pi's own reload API, so no keystrokes go to shells or drafts. Subagents are excluded.

## Waiting indicator

A session with tmux option `@tmux_visor_waiting=1` is waiting for operator input.
When unfocused, its list row and preview outline blink blue. When selected, its
preview keeps the normal selection outline while its list row keeps blinking so
the waiting state remains visible. Press Enter to clear the option before
attaching to that session.
