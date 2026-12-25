#!/usr/bin/env bash
# Latest tagged release: ./update.sh
# Named release:         ./update.sh 0.1.3
# Previous installation: ./update.sh --rollback
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/update.py" "$@"
