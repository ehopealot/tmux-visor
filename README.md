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
- `Enter`: exit the visor and attach to the selected session
- `r`: refresh immediately
- `q` or `Esc`: quit

An asterisk marks a tmux session that is currently attached.
