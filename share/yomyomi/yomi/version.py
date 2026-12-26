"""What --version tells: the release and the commit, as install.sh has noted them."""

import os

VERSION = "of an unknown version"
try:
    with open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "version"), encoding="utf-8"
    ) as _f:
        VERSION = _f.read().strip() or VERSION
except OSError:  # not installed: started from the repository
    pass
