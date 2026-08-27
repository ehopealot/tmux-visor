#!/bin/sh
# Install a launcher that keeps the source repository as the single code copy.
set -eu

SOURCE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BIN_DIR="${HOME}/.local/bin"
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/tv" <<EOF
#!/bin/sh
exec python3 "$SOURCE_DIR/tmux_visor.py" "\$@"
EOF
chmod 755 "$BIN_DIR/tv"
printf 'Installed %s\n' "$BIN_DIR/tv"
