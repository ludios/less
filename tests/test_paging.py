"""
Page through files forward and backward, and check that every screen shows
exactly what the model says it should: so no part of any line is lost,
duplicated, or shown in the wrong place.
"""
import pytest

from lessdrive import PROMPT, Less
from model import screen_lines
from screencheck import check_screen, line_index

SHORT_FILES = ["ascii", "controls", "tabs", "utf8", "crlf", "empty_lines", "no_final_newline", "one_line_no_newline", "incomplete_char_at_eof"]
LONG_FILES = ["long_lines", "nul_line"]


def page_through(path, data, rows, cols, numbers):
    """
    Page forward to the end of a file and back to the start, checking each screen.
      path, data: the file and its contents.
      rows, cols: terminal size.
      numbers:    whether to show line numbers (-N).
    """
    expected = screen_lines(data, cols, numbers)
    index = line_index(expected)
    args = ["-f", "-c", PROMPT] + (["-N"] if numbers else []) + [path]
    with Less(args, rows=rows, cols=cols) as less:
        seen = set()
        while True:
            i, eof = check_screen(less, expected, index)
            seen.update(range(i, min(i + rows - 1, len(expected))))
            if eof:
                break
            assert less.keys(" "), "less didn't become idle"
        assert seen == set(range(len(expected))), "screen lines never shown: %s" % sorted(set(range(len(expected))) - seen)[:10]
        # G finds the last screen lines by going back from the end (back_line).
        # (A file shorter than the screen is then shown at the bottom.)
        if len(expected) >= rows - 1:
            assert less.keys("G"), "less didn't become idle"
            i, eof = check_screen(less, expected, index)
            assert eof and i + rows - 1 >= len(expected)
        while i > 0:
            assert less.keys("b"), "less didn't become idle"
            i, _ = check_screen(less, expected, index)
        assert less.quit()


@pytest.mark.parametrize("numbers", [False, True], ids=["plain", "numbers"])
@pytest.mark.parametrize("cols", [80, 37])
@pytest.mark.parametrize("name", SHORT_FILES)
def test_paging(files, name, cols, numbers):
    path, data = files[name]
    page_through(path, data, 24, cols, numbers)


@pytest.mark.parametrize("numbers", [False, True], ids=["plain", "numbers"])
@pytest.mark.parametrize("name", LONG_FILES)
def test_paging_long_lines(files, name, numbers):
    path, data = files[name]
    page_through(path, data, 60, 200, numbers)


def test_wordwrap_keeps_cr_before_space(tmp_path):
    """With --wordwrap, a ^M that doesn't fit before a space starts the next screen line."""
    path = tmp_path / "cr_space"
    path.write_bytes(b"x" * 79 + b"\r more\n")
    with Less(["-c", "--wordwrap", str(path)], rows=10, cols=80) as less:
        assert less.lines()[0] == "x" * 79 + " "
        assert less.lines()[1].startswith("^M more"), less.lines()[1]
        assert less.quit()
