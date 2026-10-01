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


@pytest.mark.parametrize("numbers", [False, True], ids=["plain", "numbers"])
@pytest.mark.parametrize("name, linenum, fraction", [
    ("long_lines", 2, 0.5), ("long_lines", 4, 0.25), ("long_lines", 4, 0.75),
    ("nul_line", 2, 0.5),
    ("long_mixed", 1, 0.3), ("long_mixed", 1, 0.8), ("long_mixed", 2, 0.0), ("long_mixed", 2, 0.5),
])
def test_toggle_chop_keeps_top_left(files, name, linenum, fraction, numbers):
    path, data = files[name]
    expected = screen_lines(data, COLS, numbers)
    within = rows_within_line(data, expected, linenum)
    row = within[int(len(within) * fraction)]
    # Scroll and toggle -S in one go, so no prompt is drawn in between.
    with Less(["-f", "-c", PROMPT] + (["-N"] if numbers else []) + [path], rows=24, cols=COLS) as less:
        assert less.keys("%dj-S" % row) and less.keys("\x0c")  # ^L shows the prompt again.
        m = re.match(r"\[(\d+) (\d+)\]", less.lines()[-1])
        assert m is not None, less.lines()[-1]
        top = expected[row][0]
        assert int(m.group(2)) - 1 == column_at(data, top), "hshift should put byte %d at the left edge" % top
        width = COLS - 1 - (8 if numbers else 0)
        shown = less.lines()[0][8:] if numbers else less.lines()[0]
        want = chopped_text(data, top, width)
        assert shown.startswith(want), "left edge:\n got  %r\n want %r" % (shown, want)
        assert less.quit()
