"""
Move around files in various ways and check the line numbers less reports
(which come from its cache of line positions) against the file itself.
"""
import random
import re

import pytest

from lessdrive import PROMPT, Less
from model import line_number_at, line_starts

FILES = ["ascii", "long_lines", "no_final_newline", "crlf", "empty_lines", "nul_line"]


def check_top(less, data):
    """
    Check that the line number of the top screen line is right.
      less: the running Less.
      data: the file's contents.
    Returns the top byte offset.
    """
    prompt = less.prompt()
    assert prompt is not None, "no prompt: %r" % less.lines()[-1]
    top, linenum, _ = prompt
    assert linenum == line_number_at(data, top), "top offset %d: less says line %s" % (top, linenum)
    return top


def moves(rng, nlines):
    """
    Return a random sequence of movement commands.
      rng:    random.Random to use.
      nlines: number of lines in the file.
    """
    out = ["G", "g", "%dg" % ((nlines + 1) // 2)]
    for _ in range(40):
        out.append(rng.choice([
            "%dg" % rng.randrange(1, nlines + 1),
            "%d%%" % rng.randrange(0, 101),
            "G", "g", " ", "b", "%dj" % rng.randrange(1, 60), "%dk" % rng.randrange(1, 60),
            "d", "u",
        ]))
    return out


@pytest.mark.parametrize("pipe", [False, True], ids=["file", "pipe"])
@pytest.mark.parametrize("name", FILES)
def test_line_numbers_after_moves(files, name, pipe):
    path, data = files[name]
    nlines = len(line_starts(data))
    args = ["-f", "-c", PROMPT]
    with Less(args if pipe else args + [path], rows=24, cols=80, stdin_cmd="cat " + path if pipe else None) as less:
        for keys in moves(random.Random(name), nlines):
            assert less.keys(keys), "less didn't become idle after %r" % keys
            check_top(less, data)
        assert less.quit()


@pytest.mark.parametrize("name", FILES)
def test_goto_line(files, name):
    """Ng puts line N at the top, unless it's on the last screen."""
    path, data = files[name]
    starts = line_starts(data)
    rng = random.Random(name)
    with Less(["-f", "-c", PROMPT, path], rows=24, cols=80) as less:
        assert less.keys("G")
        last_screen_top = check_top(less, data)
        for n in [1, len(starts), (len(starts) + 1) // 2] + [rng.randrange(1, len(starts) + 1) for _ in range(15)]:
            assert less.keys("%dg" % n)
            top = check_top(less, data)
            if starts[n - 1] <= last_screen_top:
                assert top == starts[n - 1], "%dg: top is at %d, not %d" % (n, top, starts[n - 1])
        assert less.quit()


@pytest.mark.parametrize("name", FILES)
def test_total_lines(files, name):
    """The %L prompt escape (and so the -M prompt) counts the lines right."""
    path, data = files[name]
    with Less(["-f", "-c", "-Ps[%L]", path], rows=24, cols=80) as less:
        assert less.keys("G")
        m = re.match(r"\[(\d+)\]", less.lines()[-1])
        assert m is not None, less.lines()[-1]
        assert int(m.group(1)) == len(line_starts(data))
        assert less.quit()


def test_wordwrap_line_numbers_after_skipped_space(tmp_path):
    """With --wordwrap, a space that doesn't fit is dropped along with the newline after it; the next line keeps its own number."""
    path = tmp_path / "trailing_space"
    width = 80 - 8  # The -N prefix takes 8 columns.
    path.write_bytes(b"a" * width + b" \nsecond line\n" + b"b" * width + b"  \r\nfourth\n")
    with Less(["-c", "-N", "--wordwrap", str(path)], rows=10, cols=80) as less:
        numbers = [line.split()[0] for line in less.lines()[:4]]
        assert numbers == ["1", "2", "3", "4"], less.lines()[:4]
        assert less.quit()


def test_line_numbers_within_long_last_line_without_newline(tmp_path):
    """With -N, less shows a match far into a long last line that lacks a final newline without counting that line again for each screen line."""
    path = tmp_path / "long_last_line"
    path.write_bytes(b"first\n" + b"a" * 300000 + b"b" + b"a" * 300000)
    with Less(["-N", str(path)], rows=24, cols=80) as less:
        assert less.keys("/b\n", timeout=10), "still busy after 10 s"
        assert any("b" in line for line in less.lines()[:-1])
        assert less.quit()
