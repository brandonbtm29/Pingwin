#!/bin/bash
# Stops Pingwin from starting automatically when you sign in. If it's running now, it keeps running.
plist="$HOME/Library/LaunchAgents/io.github.brandonbtm29.pingwin.plist"
if [ -e "$plist" ]; then
    rm -f "$plist"
    echo "Done. Pingwin won't start automatically anymore."
else
    echo "Pingwin wasn't set to start automatically."
fi
