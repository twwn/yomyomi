#!/usr/bin/env python3
"""Prints a release's section of ChangeLog.md, for the release's page on GitHub.

Links lead to the files as they are in that release: the page on GitHub has no folder that they could start from.

usage: .github/scripts/release-notes.py 26.12
"""

import re
import sys
from pathlib import Path
from urllib.parse import urljoin

CHANGELOG = Path(__file__).parents[2] / "ChangeLog.md"


def notes(changelog, version):
    section = re.search(rf"^## {re.escape(version)}\n(.*?)(?=^## |\Z)", changelog, re.MULTILINE | re.DOTALL)
    if not section or not section[1].strip():
        sys.exit(f"ChangeLog.md has no section {version}")
    page = f"https://github.com/twwn/yomyomi/blob/{version}/ChangeLog.md"
    return re.sub(r"(?<=\]\()[^)\s]+", lambda link: urljoin(page, link[0]), section[1].strip())


if __name__ == "__main__":
    print(notes(CHANGELOG.read_text(encoding="utf-8"), sys.argv[1]))
