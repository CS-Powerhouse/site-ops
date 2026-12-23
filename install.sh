#!/bin/sh
# Installs or upgrades CS Powerhouse Site Ops on macOS or Linux, with the Python already on this computer.
# It needs Python 3.12 or newer; when that is missing it says how to get it (and on a Mac with Homebrew,
# offers to do it). Everything else it downloads into one private folder. Run: sh install.sh
cd "$(dirname "$0")" || exit 1

find_python() {
    for candidate in python3.14 python3.13 python3.12 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
           "$candidate" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 12) else 1)' >/dev/null 2>&1; then
            command -v "$candidate"
            return 0
        fi
    done
    return 1
}

ask() {
    case " $* " in *" --yes "*) echo "$1 [Y/n] -> yes (--yes)"; return 0 ;; esac
    [ -t 0 ] || { echo "$1 [Y/n] -> yes (no one to ask)"; return 0; }
    printf '%s [Y/n] ' "$1"
    read -r answer
    case "$answer" in ""|y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

PYTHON=$(find_python)
if [ -z "$PYTHON" ]; then
    echo
    echo "Python 3.12 or newer is needed and was not found on this computer."
    if [ "$(uname)" = "Darwin" ] && command -v brew >/dev/null 2>&1 && ask "Install it with Homebrew (brew install python@3.12)?" "$@"; then
        brew install python@3.12
        PYTHON=$(find_python)
    fi
fi
if [ -z "$PYTHON" ]; then
    echo "Install Python 3.12 or newer, then run this again:"
    echo "  macOS with Homebrew:  brew install python@3.12"
    echo "  Debian or Ubuntu:     sudo apt install python3 python3-venv"
    echo "  Fedora:               sudo dnf install python3"
    echo "  Any system:           https://www.python.org/downloads/"
    exit 2
fi

exec "$PYTHON" installer/site_ops_installer.py install "$@"
