#!/usr/bin/env bash
# The packages that docs/install.md names for Ubuntu, one per line.
set -euo pipefail
sed -n '/^sudo apt install/,/^```$/p' "$(dirname "$0")/../../docs/install.md" | tr -s ' \134' '\n' |
    grep -vxE -e '|sudo|apt|install|-.*|```'
