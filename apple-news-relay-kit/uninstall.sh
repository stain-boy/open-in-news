#!/usr/bin/env bash
# Stops the relay and removes its service. Deletes no folders: it tells you what is left.
set -uo pipefail
DEST="${DEST:-$HOME/apple-news-relay}"
SERVICE="applenewsrelay"
if systemctl --user show-environment >/dev/null 2>&1; then
  systemctl --user disable --now "$SERVICE.service" 2>/dev/null
  rm -f "$HOME/.config/systemd/user/$SERVICE.service"
  systemctl --user daemon-reload
fi
pkill -f "$DEST/apple-news-search-relay/relay.py" 2>/dev/null
cat <<DONE
The relay is stopped and its service is removed.

Left in place, for you to delete if you want them gone:
  $DEST                      the relay, the signer and its data (includes the token)
  ~/.cargo  ~/.rustup        Rust, only if this kit installed it and nothing else uses it
  your reverse proxy entry   for example ~/.apps/nginx/proxy.d/applenewsrelay.conf (reload nginx after removing it)
DONE
