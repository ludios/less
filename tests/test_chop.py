"""
Toggling -S (chop long lines) while partway down a wrapped long line
should keep the same character at the top left of the screen.
"""
import re

import pytest

from lessdrive import Less
from model import chopped_text, column_at, line_starts, screen_lines

PROMPT = "-Ps[%bt %c]"
COLS = 80


def rows_within_line(data, expected, linenum):
    """
    Return the indexes of the screen lines which continue a line.
      data:     the file's contents.
      expected: model.screen_lines() for it.
      linenum:  the line's number.
    """
    starts = line_starts(data)
    line_start = starts[linenum - 1]
    line_end = starts[linenum] if linenum < len(starts) else len(data) + 1
    return [i for i, (offset, _) in enumerate(expected) if line_start < offset < line_end]


@pytest.mark.parametrize("name, linenum, fraction", [
    ("long_lines", 2, 0.5), ("long_lines", 4, 0.25), ("long_lines", 4, 0.75),
    ("nul_line", 2, 0.5),
    ("long_mixed", 1, 0.3), ("long_mixed", 1, 0.8), ("long_mixed", 2, 0.0), ("long_mixed", 2, 0.5),
])
def test_toggle_chop_keeps_top_left(files, name, linenum, fraction):
    path, data = files[name]
    expected = screen_lines(data, COLS)
    within = rows_within_line(data, expected, linenum)
    row = within[int(len(within) * fraction)]
    with Less(["-f", "-c", PROMPT, path], rows=24, cols=COLS) as less:
        assert less.keys("%dj" % row)
        m = re.match(r"\[(\d+) (\d+)\]", less.lines()[-1])
        top = int(m.group(1))
        assert top == expected[row][0]
        assert less.keys("-S") and less.keys("\x0c")  # ^L shows the prompt again.
        m = re.match(r"\[(\d+) (\d+)\]", less.lines()[-1])
        assert m is not None, less.lines()[-1]
        assert int(m.group(2)) - 1 == column_at(data, top), "hshift should put byte %d at the left edge" % top
        want = chopped_text(data, top, COLS - 1)
        assert less.lines()[0].startswith(want), "left edge:\n got  %r\n want %r" % (less.lines()[0], want)
        assert less.quit()
