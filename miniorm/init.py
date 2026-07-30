"""Compatibility module.

Use ``database.__init__`` through normal package imports. This file exists
because the requested project layout explicitly included ``init.py``.
"""

from . import *  # noqa: F401,F403
