"""What goes into the journal and the log files: what failed and where. Never what is read, heard or asked, nor the name
of a file. `debug = true` in settings.toml adds the messages of errors, and what the libraries say."""

import os
import sys
import threading
import traceback

from .settings import DEBUG

_own = None  # stderr, once silence() has taken it from the libraries


def begin(models=False):
    """At the start of each program: errors that nobody catches are told in the same way. `models`: silence() too."""
    if models and not DEBUG:
        silence()

    def ended(_, error, trace):
        if isinstance(error, KeyboardInterrupt):
            sys.__excepthook__(type(error), error, trace)
        else:
            wrong("ended", error)

    def in_thread(what):
        if what.exc_value and not isinstance(what.exc_value, SystemExit):
            wrong("a thread ended", what.exc_value)

    sys.excepthook, threading.excepthook = ended, in_thread
    sys.unraisablehook = lambda what: wrong("left aside", what.exc_value) if what.exc_value else None


def silence():
    """A library can print the text that it cannot deal with, also one in C or another program: from here on only this
    module writes to stderr. stdout goes the same way: core.py keeps the real one for the events."""
    global _own
    sys.stdout.flush()
    sys.stderr.flush()
    _own = os.fdopen(os.dup(2), "w", encoding="utf-8")
    nothing = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nothing, 1)
    os.dup2(nothing, 2)
    os.close(nothing)


def note(words, file=None):
    """`words` must not hold anything of the user's."""
    print(words, file=file or _own or sys.stderr, flush=True)


def wrong(where, error, file=None):
    if DEBUG:
        note(f"{where}: {''.join(traceback.format_exception(error))}", file)
        return
    chain = []
    while error and error not in chain:
        chain.append(error)
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    for e in reversed(chain):
        why = f" ({os.strerror(e.errno)})" if isinstance(e, OSError) and isinstance(e.errno, int) else ""
        places = (f"{os.path.basename(f.f_code.co_filename)}:{line}" for f, line in traceback.walk_tb(e.__traceback__))
        note(f"{where}: {type(e).__name__}{why} at {' > '.join(places) or 'an unknown place'}", file)
