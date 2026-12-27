#!/bin/bash
# Runs Pingwin on a Mac. Before each start it installs the newest release from GitHub, and it restarts Pingwin
# if it crashes. start_hidden.sh runs this in the background (PINGWIN_HIDDEN=1). Ctrl+C stops it.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export PYTHONUTF8=1
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1
cd "$root" || exit 1
python="$root/.venv/bin/python"
pid_file="$root/.pingwin-runner.pid"

# Shows a message, also when there's no window to print it in.
say() {
    echo "$1"
    if [ -n "$PINGWIN_HIDDEN" ] && [ -z "$PINGWIN_NO_DIALOGS" ]; then
        osascript -e 'on run argv' -e 'display dialog (item 1 of argv) with title "Pingwin" buttons {"OK"} default button 1 with icon caution giving up after 600' -e 'end run' "$1" >/dev/null 2>&1 &
    fi
}

update() {
    [ -d .git ] && command -v git >/dev/null || return 0
    local before after target
    before="$(git rev-parse HEAD 2>/dev/null)"
    if ! git fetch --quiet 2>/dev/null; then
        echo "Couldn't fetch updates from GitHub; starting the current version."
        return 0
    fi
    target="$("$python" -m pingwin.updater --target)" # the newest signed release, if it's new here
    [ -n "$target" ] || return 0
    if ! git merge --ff-only --quiet "$target" 2>/dev/null; then
        # GitHub's history was rewritten (for example to remove names). Follow it only if this Mac's version is on
        # GitHub's list of replaced commits and nothing was changed here.
        if git show "$target:.github/rewritten-commits.txt" 2>/dev/null | grep -qx "$before" && git diff --quiet HEAD; then
            echo "GitHub's history was tidied up; switching to it."
            git reset --hard --quiet "$target"
        else
            echo "This Mac's code differs from GitHub's, so it can't update by itself; starting the current version."
            return 0
        fi
    fi
    after="$(git rev-parse HEAD 2>/dev/null)"
    if [ "$before" != "$after" ]; then
        echo "Updated to ${after:0:7}. Installing..."
        "$python" -m pip install -e . -c constraints.txt --quiet --disable-pip-version-check
        exec /bin/bash "$root/scripts/macos/run_pingwin.sh" # this script may be newer too
    fi
}

# Everything below is read before it runs, so an update can replace this file meanwhile.
main() {
    local other code
    if [ ! -x "$python" ]; then
        say "Pingwin isn't set up on this Mac yet. Run scripts/macos/setup.sh first."
        exit 2
    fi
    other="$(cat "$pid_file" 2>/dev/null)"
    if [ -n "$other" ] && [ "$other" != "$$" ] && ps -o command= -p "$other" 2>/dev/null | grep -q run_pingwin.sh; then
        echo "Pingwin is already running on this Mac, so this one won't start."
        exit 4
    fi
    echo "$$" >"$pid_file"
    trap 'rm -f "$pid_file"; exit 143' TERM INT HUP
    while true; do
        update
        "$python" -m pingwin
        code=$?
        case $code in
        2)
            rm -f "$pid_file"
            say "Pingwin stopped because of a settings problem. The end of logs/pingwin.log in the Pingwin folder says what's wrong. Fix it, then start Pingwin again."
            exit 2
            ;;
        3)
            echo "Restarting to install an update..."
            sleep "${PINGWIN_RESTART_WAIT:-2}"
            ;;
        4)
            rm -f "$pid_file"
            echo "Pingwin is already running on this Mac."
            exit 4
            ;;
        5)
            rm -f "$pid_file"
            echo "Pingwin was stopped."
            exit 0
            ;;
        *)
            echo "Pingwin stopped (exit code $code). Restarting in 15 seconds..."
            sleep "${PINGWIN_RESTART_WAIT:-15}"
            ;;
        esac
    done
}

main "$@"
exit
