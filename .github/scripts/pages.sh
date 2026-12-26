#!/usr/bin/env bash
# Puts what .github/workflows/pages.yml builds the website from into a new folder: the pages, and the files that they show
# or link to, each at its place in the repository.
#
# usage: .github/scripts/pages.sh FOLDER
set -euo pipefail

cd "$(dirname "$0")/../.."
mkdir -p "$(dirname "$1")"
mkdir "$1"  # not into an old one
cp -R .github/pages/. "$1/"
cp -R --parents ./*.md LICENSE constraints.txt docs examples share/yomyomi/yomyomi.svg test/recorded/README.md "$1/"
rm "$1/AGENTS.md"
