#!/usr/bin/env bash
# usage: apt-install.sh PACKAGE...
#
# apt tries each file again by itself, but a mirror that is down for minutes outlasts that: three rounds, a minute apart.
set -euo pipefail
for attempt in 1 2 3; do
    sudo rm -f /etc/apt/sources.list.d/*microsoft*  # often refuses, and nothing is needed from there
    if sudo apt-get -qq update && sudo apt-get install -y --no-install-recommends "$@"; then exit; fi
    [ "$attempt" = 3 ] || sleep 60
done
exit 1
