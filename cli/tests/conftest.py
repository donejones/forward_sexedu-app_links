import io

import pytest
from rich.console import Console

from megadash.ui.prompts import Prompter


class Script:
    """Feeds scripted lines to the Prompter; raises EOFError when exhausted."""

    def __init__(self, lines):
        self.lines = list(lines)

    def __call__(self):
        if not self.lines:
            raise EOFError
        return self.lines.pop(0)


@pytest.fixture
def make_prompter():
    def _make(lines):
        buf = io.StringIO()
        console = Console(file=buf, width=140, force_terminal=False, color_system=None)
        p = Prompter(console, Script(lines))
        p.buf = buf
        return p

    return _make
