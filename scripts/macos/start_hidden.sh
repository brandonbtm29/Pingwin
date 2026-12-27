#!/bin/bash
# Starts Pingwin in the background, with no window. Its log is logs/pingwin.log (also on the dashboard's Logs tab).
# Stop it from the dashboard (Status > Stop Pingwin) or with scripts/macos/stop_pingwin.sh.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1
mkdir -p "$root/logs"
PINGWIN_HIDDEN=1 nohup /bin/bash "$root/scripts/macos/run_pingwin.sh" </dev/null >"$root/logs/launcher.log" 2>&1 &
