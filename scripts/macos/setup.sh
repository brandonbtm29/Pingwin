#!/bin/bash
# One-time setup on a Mac: makes .venv, installs Pingwin and writes this Mac's .env. It doesn't start anything.
#   scripts/macos/setup.sh                                          asks what it needs
#   scripts/macos/setup.sh --data FOLDER --name NAME --laptop yes   asks nothing
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1
cd "$root" || exit 1
data="" name="" laptop=""
while [ $# -gt 0 ]; do
    case "$1" in
    --data) data="$2" ;;
    --name) name="$2" ;;
    --laptop) laptop="$2" ;;
    *)
        echo "Unknown option: $1"
        exit 1
        ;;
    esac
    shift 2 || exit 1
done

if [ ! -x .venv/bin/python ]; then
    for py in python3.13 python3.12 python3.11; do
        for dir in /opt/homebrew/bin /usr/local/bin "/Library/Frameworks/Python.framework/Versions/${py#python}/bin"; do
            [ -x "$dir/$py" ] && found="$dir/$py" && break 2
        done
    done
    if [ -z "$found" ]; then
        echo "Pingwin needs Python 3.11, 3.12 or 3.13. Get it from https://www.python.org/downloads/ or with"
        echo "Homebrew (brew install python@3.12), then run this again."
        exit 1
    fi
    echo "Setting up with $found..."
    "$found" -m venv .venv || exit 1
fi
.venv/bin/python -m pip install -e . -c constraints.txt --quiet --disable-pip-version-check || {
    echo "Installing Pingwin failed. The error is above."
    exit 1
}

if [ -e .env ]; then
    echo ".env already exists, so it was left alone."
else
    if [ -z "$data" ]; then
        read -r -p "Where is the shared Pingwin settings folder (the SyncThing one)? " data
    fi
    data="${data/#\~/$HOME}"
    if [ ! -d "$data" ]; then
        echo "There's no folder at: $data"
        exit 1
    fi
    if [ -z "$name" ]; then
        read -r -p "What should this Mac be called in the PC list? " name
    fi
    if [ -z "$name" ]; then
        echo "It needs a name: a Mac's own name can change with the network it's on."
        exit 1
    fi
    if [ -z "$laptop" ]; then
        read -r -p "Is it a laptop that backs up another PC? It then stays silent whenever it can't tell who's answering. [Y/n] " laptop
    fi
    case "$laptop" in [nN]*) laptop=no ;; *) laptop=yes ;; esac
    {
        echo "# This Mac's own Pingwin settings. Not synced, not committed. Restart Pingwin after a change."
        echo "PINGWIN_DATA='$data'"
        echo "PINGWIN_NODE='$name'"
        echo "PINGWIN_LAPTOP=$laptop"
        echo "# Both other PCs are down and this laptop's files may be out of date: take over anyway?"
        echo "PINGWIN_TAKE_OVER_WITH_OLD_FILES=yes"
    } >.env
    echo "Wrote .env for $name. Add \"$name\" to the end of the PC list on the dashboard (PCs & failover)."
fi
echo "Setup done. Start Pingwin with scripts/macos/start_hidden.sh"
