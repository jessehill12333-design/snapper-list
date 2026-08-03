#!/usr/bin/env bash
# Record only this top-level parent; nested run.sh calls inherit the guard.
# shellcheck source=/dev/null
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)/_code/_maintenance/record-script-usage.sh"
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

usage() {
    cat <<'EOF'
Usage: ./run.sh COMMAND

Commands:
  start     Start the installed snapper-list service
  stop      Stop the snapper-list service
  restart   Restart the snapper-list service
  status    Show the snapper-list service state
  tray      Run the tray indicator in the foreground
  install   Install and enable the snapper-list user service
  help      Show this help
EOF
}

SERVICE=snapper-list.service

case "${1:---help}" in
    start|stop|restart)
        systemctl --user "$1" "$SERVICE"
        ;;
    status)
        exec systemctl --user status "$SERVICE" --no-pager
        ;;
    tray)
        exec python3 "$REPO_ROOT/snapper-list.py"
        ;;
    install)
        exec "$REPO_ROOT/install.sh"
        ;;
    help|--help|-h)
        usage
        ;;
    *)
        printf 'ERROR: unknown command: %s\n\n' "$1" >&2
        usage >&2
        exit 2
        ;;
esac
