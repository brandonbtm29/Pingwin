#!/bin/bash
# Opens Pingwin's dashboard in your browser and signs you in, starting Pingwin in the background first if it isn't
# running. The Pingwin Dashboard app does the same.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1

is_up() {
    local where
    [ -r "$root/.dashboard-url" ] || return 1
    where="$(head -n 1 "$root/.dashboard-url" | sed -E 's#^https?://([^/]+).*#\1#')"
    nc -z -G 2 "${where%:*}" "${where##*:}" >/dev/null 2>&1
}

if ! is_up; then
    osascript -e 'display notification "Starting Pingwin…" with title "Pingwin"' >/dev/null 2>&1
    /bin/bash "$root/scripts/macos/start_hidden.sh"
    for _ in $(seq 45); do
        sleep 2
        is_up && break
    done
    if ! is_up; then
        osascript -e 'display dialog "Pingwin didn'"'"'t start within 90 seconds. The end of logs/pingwin.log or logs/launcher.log in the Pingwin folder says why." with title "Pingwin" buttons {"OK"} default button 1 with icon caution' >/dev/null 2>&1
        exit 1
    fi
fi
open "$(head -n 1 "$root/.dashboard-url")"
