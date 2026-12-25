#!/usr/bin/env bash
# Installs the Apple News search relay for one user on a Linux box or seedbox.
# No root, no sudo, no Docker. Everything goes in one folder (default ~/apple-news-relay)
# plus one systemd user unit. Safe to run again: finished steps are skipped.
#
#   ./install.sh                 install, start, and print what to do next
#   DEST=/some/folder ./install.sh
#   PORT=8765 ./install.sh       local port the relay listens on (127.0.0.1 only)
#   ASSUME_YES=1 ./install.sh    don't ask before installing Rust
#   JOBS=2 ./install.sh          build with this many cores (keep it low on shared boxes)
set -euo pipefail

DEST="${DEST:-$HOME/apple-news-relay}"
PORT="${PORT:-8765}"
JOBS="${JOBS:-2}"
SERVICE="applenewsrelay"
PERUN_REPO="https://github.com/lazyeel/perun.git"
PERUN_COMMIT="c622ca951169fe2f801c6c3e034dd3ade366a786"   # the commit the relay was written against
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$HERE/apple-news-search-relay"

say()  { printf '\n== %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die()  { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

say "Checking this machine"
[ "$(id -u)" != 0 ] || [ "${ALLOW_ROOT:-0}" = 1 ] || die "Run this as your normal user, not root."
[ -f "$SRC/relay.py" ] || die "relay.py not found in $SRC. Keep the apple-news-search-relay folder next to install.sh."
for tool in python3 git curl cc; do
  command -v "$tool" >/dev/null 2>&1 || die "'$tool' is not installed. Ask the host to add it (cc comes with gcc or build-essential)."
done
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || die "Python 3.10 or newer is needed (found $(python3 -V 2>&1))."
ARCH="$(uname -m)"
[ "$ARCH" = x86_64 ] || warn "This has only been run on x86_64. On $ARCH the signer may not build or run."
if curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/" 2>/dev/null; then
  systemctl --user is-active --quiet "$SERVICE" 2>/dev/null || die "Something else is already listening on port $PORT. Run again with PORT=<another port>."
fi
echo "OK: $(python3 -V), $ARCH, installing into $DEST, port $PORT"

say "Copying the relay"
mkdir -p "$DEST/data"
chmod 700 "$DEST/data"
if [ ! -f "$DEST/apple-news-search-relay/relay.py" ]; then
  cp -R "$SRC" "$DEST/apple-news-search-relay"
fi
RELAY="$DEST/apple-news-search-relay/relay.py"
for name in update.sh update.py; do
  if [ ! -e "$DEST/$name" ]; then
    cp "$HERE/$name" "$DEST/$name"
    chmod 700 "$DEST/$name"
  fi
done
# The relay listens on every network interface as shipped. Limit it to this machine,
# so the only way in is the HTTPS reverse proxy you put in front of it.
if grep -q 'ThreadingHTTPServer(("0.0.0.0", port)' "$RELAY"; then
  cp "$RELAY" "$RELAY.orig"
  sed -i 's/ThreadingHTTPServer(("0.0.0.0", port)/ThreadingHTTPServer(("127.0.0.1", port)/' "$RELAY"
  echo "Changed the relay to listen on 127.0.0.1 only (original kept as relay.py.orig)."
elif grep -q 'ThreadingHTTPServer(("127.0.0.1", port)' "$RELAY"; then
  echo "Relay already listens on 127.0.0.1 only."
else
  warn "Couldn't find the listening address in relay.py. It may be open to the network: check before exposing it."
fi

say "Rust (needed once, to build the signer)"
[ -f "$HOME/.cargo/env" ] && . "$HOME/.cargo/env"
if ! command -v cargo >/dev/null 2>&1; then
  if [ "${ASSUME_YES:-0}" != 1 ]; then
    read -r -p "Rust isn't installed. Install it for this user only, into ~/.cargo and ~/.rustup (about 600 MB)? [y/N] " answer
    [ "$answer" = y ] || [ "$answer" = Y ] || die "Rust is needed to build the signer. Nothing else was changed."
  fi
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs -o "$DEST/rustup-init.sh"
  sh "$DEST/rustup-init.sh" -y --profile minimal --no-modify-path
  rm -f "$DEST/rustup-init.sh"
  . "$HOME/.cargo/env"
fi
echo "OK: $(cargo --version)"

say "Building the signer (Perun, pinned commit). A few minutes the first time."
PERUN_BIN="$DEST/perun/target/release/perun"
if [ ! -x "$PERUN_BIN" ]; then
  mkdir -p "$DEST/perun"
  cd "$DEST/perun"
  if [ ! -d .git ]; then
    git init -q .
    git remote add origin "$PERUN_REPO"
  fi
  git fetch -q --depth 1 origin "$PERUN_COMMIT"
  git checkout -q --detach FETCH_HEAD
  CARGO_BUILD_JOBS="$JOBS" nice -n 19 cargo build --release --locked --bin perun
fi
[ -x "$PERUN_BIN" ] || die "The signer didn't build. Read the cargo output above."
echo "OK: $PERUN_BIN"

say "Start script"
cat > "$DEST/run.sh" <<RUN
#!/usr/bin/env bash
# Starts the relay in the foreground. Used by the service; also fine to run by hand.
export PERUN_BIN="$PERUN_BIN"
export DATA_DIR="$DEST/data"
export PORT="$PORT"
export PYTHONUNBUFFERED=1
cd "$DEST"
exec "$(command -v python3)" "$RELAY"
RUN
chmod 700 "$DEST/run.sh"

say "Service"
if systemctl --user show-environment >/dev/null 2>&1; then
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/$SERVICE.service" <<UNIT
[Unit]
Description=Apple News search relay
After=network-online.target

[Service]
ExecStart=$DEST/run.sh
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
  systemctl --user daemon-reload
  systemctl --user enable --now "$SERVICE.service"
  # Keeps your services running after you log out. Some hosts don't allow it.
  loginctl enable-linger "$USER" 2>/dev/null || warn "Couldn't enable linger. The relay may stop when you log out: ask the host, or use the cron line in the README."
  MANAGED=1
else
  warn "No systemd user services here. Starting the relay in the background instead."
  pgrep -f "$RELAY" >/dev/null 2>&1 || nohup "$DEST/run.sh" >> "$DEST/relay.log" 2>&1 &
  MANAGED=0
fi

say "Waiting for the relay (the first start downloads about 36 MB from Apple)"
TOKEN_FILE="$DEST/data/relay-token"
READY=0
for _ in $(seq 1 $(( ${WAIT_SECONDS:-180} / 2 ))); do
  if [ -s "$TOKEN_FILE" ] && curl -s --max-time 5 -X POST -H "Authorization: Bearer $(cat "$TOKEN_FILE")" \
       "http://127.0.0.1:$PORT/health" 2>/dev/null | grep -q '"status": *"ready"'; then
    READY=1; break
  fi
  sleep 2
done
if [ "$READY" != 1 ]; then
  [ "$MANAGED" = 1 ] && echo "Look at: journalctl --user -u $SERVICE -n 50" || echo "Look at: tail -n 50 $DEST/relay.log"
  die "The relay didn't report ready in time."
fi

cat <<DONE

== Done. The relay is running on http://127.0.0.1:$PORT (this machine only).

Next:
  1. Put HTTPS in front of it (README, "Put HTTPS in front").
  2. Give the address and the token to the extension (README, "Connect the extension").

The token is a password. Read it with:
  cat $TOKEN_FILE
DONE
