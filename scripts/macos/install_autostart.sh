#!/bin/bash
# Makes Pingwin start in the background when you sign in to this Mac (no admin needed). It doesn't start it now.
# Undo with scripts/macos/remove_autostart.sh.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1
label="io.github.brandonbtm29.pingwin"
plist="$HOME/Library/LaunchAgents/$label.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$root/logs"
rm -f "$plist"
plutil -create xml1 "$plist" &&
    plutil -insert Label -string "$label" "$plist" &&
    plutil -insert ProgramArguments -array "$plist" &&
    plutil -insert ProgramArguments.0 -string /bin/bash "$plist" &&
    plutil -insert ProgramArguments.1 -string "$root/scripts/macos/run_pingwin.sh" "$plist" &&
    plutil -insert EnvironmentVariables -dictionary "$plist" &&
    plutil -insert EnvironmentVariables.PINGWIN_HIDDEN -string 1 "$plist" &&
    plutil -insert RunAtLoad -bool true "$plist" &&
    plutil -insert StandardOutPath -string "$root/logs/launcher.log" "$plist" &&
    plutil -insert StandardErrorPath -string "$root/logs/launcher.log" "$plist" || {
    rm -f "$plist"
    echo "Couldn't set Pingwin to start when you sign in."
    exit 1
}
echo "Done. Pingwin will start in the background each time you sign in to this Mac."
