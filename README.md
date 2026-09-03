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
- `q` or `Esc`: quit

Sessions are listed alphabetically. An asterisk marks the currently selected session.

## Waiting indicator

A session with tmux option `@tmux_visor_waiting=1` is waiting for operator input.
When unfocused, its list row and preview outline blink blue. When selected, its
preview keeps the normal selection outline while its list row keeps blinking so
the waiting state remains visible. Press Enter to clear the option before
attaching to that session.
