#!/bin/bash
# Stops Pingwin on this Mac: asks it to stop politely through the dashboard, then makes sure.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1
pid_file="$root/.pingwin-runner.pid"
pid="$(cat "$pid_file" 2>/dev/null)"

running() {
    [ -n "$pid" ] && ps -o command= -p "$pid" 2>/dev/null | grep -q run_pingwin.sh
}

if ! running; then
    echo "Pingwin isn't running."
    exit 0
fi
if [ -r "$root/.dashboard-url" ] && [ -r "$root/.dashboard-key" ]; then
    base="$(head -n 1 "$root/.dashboard-url" | sed -E 's#^(https?://[^/]+).*#\1#')"
    # The key goes in through standard input, so it isn't visible in the list of running programs.
    if printf 'header = "Cookie: pingwin_dashboard=%s"\n' "$(head -n 1 "$root/.dashboard-key")" |
        curl -K - -fsS -m 10 -o /dev/null -X POST -H "X-Pingwin: 1" -H "Origin: $base" \
            -H "Content-Type: application/json" -d '{"action":"stop"}' "$base/api/action" 2>/dev/null; then
        echo "Asked Pingwin to stop..."
        for _ in $(seq 15); do
            running || break
            sleep 1
        done
    fi
fi
if running; then
    children="$(pgrep -P "$pid")"
    kill "$pid" 2>/dev/null # first, so it doesn't start Pingwin again
    [ -n "$children" ] && kill $children 2>/dev/null
    for _ in $(seq 10); do
        running || break
        sleep 1
    done
    running && kill -9 "$pid" $children 2>/dev/null
    rm -f "$pid_file"
fi
echo "Pingwin is stopped."
