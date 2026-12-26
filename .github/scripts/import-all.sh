#!/usr/bin/env bash
# Whether every module of the installed yomyomi loads in the Python it runs in, with the packages that it names at its top.
set -euo pipefail
base=~/.local/share/yomyomi
cd "$base"
for module in yomi/*.py; do
    name=${module//\//.} python="$base/venv/bin/python"
    case $module in
        yomi/window.py | yomi/compositor.py | yomi/capture.py | yomi/webpage.py | yomi/desktop.py) python=/usr/bin/python3 ;;  # GTK is the system's
    esac
    echo "$module"
    "$python" -c "import sys; sys.path.insert(0, '.'); import ${name%.py}"
done
