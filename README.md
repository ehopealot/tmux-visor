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
