"""
Toggling -S (chop long lines) while partway down a wrapped long line
should keep the same character at the top left of the screen.
"""
import re

import pytest

from lessdrive import Less
from model import column_at, screen_lines

PROMPT = "-Ps[%bt %c]"


@pytest.mark.parametrize("name, fraction", [("long_lines", 0.25), ("long_lines", 0.75), ("nul_line", 0.5)])
def test_toggle_chop_keeps_top_left(files, name, fraction):
    path, data = files[name]
    expected = screen_lines(data, 80)
    starts = [offset for offset, _ in expected]
    line_of = [data.rfind(b"\n", 0, offset) + 1 for offset in starts]
    longest = max(set(line_of), key=line_of.count)
    # A screen line partway down the longest line.
    within = [i for i, line_start in enumerate(line_of) if line_start == longest and starts[i] != line_start]
    row = within[int(len(within) * fraction)]
    with Less(["-f", "-c", PROMPT, path], rows=24, cols=80) as less:
        assert less.keys("%dj" % row)
        m = re.match(r"\[(\d+) (\d+)\]", less.lines()[-1])
        top = int(m.group(1))
        assert top == expected[row][0]
        assert less.keys("-S") and less.keys("\x0c")  # ^L shows the prompt again.
        m = re.match(r"\[(\d+) (\d+)\]", less.lines()[-1])
        assert m is not None, less.lines()[-1]
        assert int(m.group(2)) - 1 == column_at(data, top), "hshift should put byte %d at the left edge" % top
        assert less.quit()
