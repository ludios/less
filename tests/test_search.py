"""
Search for markers placed at awkward spots (line starts and ends, a CR,
the end of a file with no final newline, and in a 600 KB line next to the
boundaries of the pieces search_range reads long lines in), and check that
less shows each match, highlighted, on a screen the model agrees with.
"""
import random
import shlex

import pytest

from lessdrive import PROMPT, Less, has_pcre2
from model import line_number_at, screen_lines
from screencheck import check_screen, line_index

ROWS, COLS = 50, 200
PIECE = 256 * 1024
FILLER = bytes(c for c in range(0x20, 0x7f) if c != ord("#"))
# Offsets within the long line; STRADDLE puts a marker across a piece boundary.
LONG_LINE = 600000
LONG_MARKERS = [10, PIECE - 30, PIECE + 5, 2 * PIECE - 30, 2 * PIECE, 2 * PIECE + 100, LONG_LINE - 7]
STRADDLE = PIECE - 3


def marker(k):
    """Return the k-th marker: 7 bytes, found nowhere else in the file."""
    return b"#M%04d#" % k


def filler(rng, n):
    """Return n bytes of printable ASCII without '#'."""
    return bytes(rng.choice(FILLER) for _ in range(n))


def make_marker_file(rng):
    """
    Build the file to search.
      rng: random.Random to use.
    Returns (contents, {marker: offset}, the straddling marker).
    """
    out = bytearray()
    offsets = {}
    k = 0

    def put_marker():
        nonlocal k
        k += 1
        offsets[marker(k)] = len(out)
        out.extend(marker(k))

    out += b"first line "
    put_marker()
    out += b" here\n"
    put_marker()
    out += b" at the start\n" + filler(rng, 3000) + b"\nat the end "
    put_marker()
    out += b"\n"
    line_start = len(out)
    line = bytearray(filler(rng, LONG_LINE))
    out += line
    for off in LONG_MARKERS:
        k += 1
        out[line_start + off:line_start + off + 7] = marker(k)
        offsets[marker(k)] = line_start + off
    k += 1
    straddler = marker(k)
    out[line_start + STRADDLE:line_start + STRADDLE + 7] = straddler
    out += b"\ncrlf "
    put_marker()
    out += b"\r\n"
    for _ in range(30):
        out += filler(rng, rng.randrange(0, 300)) + b"\n"
    out += filler(rng, 5000)
    put_marker()
    return bytes(out), offsets, straddler


@pytest.fixture(scope="module")
def marker_file(tmp_path_factory):
    """Write the file to search; returns (path, contents, offsets, straddler)."""
    data, offsets, straddler = make_marker_file(random.Random(2))
    path = tmp_path_factory.mktemp("search") / "markers"
    path.write_bytes(data)
    return str(path), data, offsets, straddler


def marker_cells(expected, top, rows, offset, length):
    """
    Find where a marker appears on the screen.
      expected: model.screen_lines() for the file (all ASCII, no -N).
      top:      index in expected of the top screen line.
      rows:     number of screen lines showing the file.
      offset:   byte offset of the marker; length: its length.
    Returns a list of (row, col) of its visible characters.
    """
    cells = []
    for row in range(rows):
        i = top + row
        if i >= len(expected):
            break
        start = expected[i][0]
        end = expected[i + 1][0] if i + 1 < len(expected) else start + COLS
        for b in range(max(offset, start), min(offset + length, end)):
            cells.append((row, b - start))
    return cells


def check_highlighted(less, expected, top, data, offsets, length=None):
    """
    Check that every marker on the screen shows its text, highlighted.
      less:     the running Less.
      expected: model.screen_lines() for the file.
      top:      index in expected of the top screen line.
      data:     the file's contents.
      offsets:  {marker: offset} of the markers to check.
      length:   how much of each marker the search matched (all of it if None).
    Returns how many markers were (at least partly) on the screen.
    """
    screen = less.lines()
    shown = 0
    for m, offset in offsets.items():
        cells = marker_cells(expected, top, less.rows - 1, offset, length or len(m))
        if not cells:
            continue
        shown += 1
        for row, col in cells:
            assert less.reversed_cells(row)[col], "%s not highlighted at row %d col %d" % (m, row, col)
            assert screen[row][col] == chr(data[expected[top + row][0] + col])
    return shown


def search_and_check(marker_file, keys, m):
    """
    Search, then check the screen and that the marker is shown highlighted.
      marker_file: from the fixture.
      keys:        keys that do the search.
      m:           the marker searched for.
    """
    path, data, offsets, _ = marker_file
    expected = screen_lines(data, COLS)
    with Less(["-f", "-c", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys(keys), "less didn't become idle"
        top, _ = check_screen(less, expected, line_index(expected))
        assert check_highlighted(less, expected, top, data, {m: offsets[m]}) == 1, "%s isn't on the screen" % m
        assert less.quit()


ALL_MARKERS = list(make_marker_file(random.Random(2))[1])


@pytest.mark.parametrize("m", ALL_MARKERS, ids=[m.decode() for m in ALL_MARKERS])
def test_search_forward(marker_file, m):
    search_and_check(marker_file, "/" + m.decode() + "\n", m)


@pytest.mark.parametrize("m", ALL_MARKERS, ids=[m.decode() for m in ALL_MARKERS])
def test_search_backward(marker_file, m):
    search_and_check(marker_file, "G?" + m.decode() + "\n", m)


@pytest.mark.xfail(strict=True, reason="search_range reads lines over 256 KiB in pieces, and a match can't span two pieces")
def test_search_across_piece_boundary(marker_file):
    path, data, offsets, straddler = marker_file
    search_and_check((path, data, {straddler: data.index(straddler)}, straddler), "/" + straddler.decode() + "\n", straddler)


def test_n_visits_each_line_with_a_match(marker_file):
    """n goes to each line containing a match, in order, with the right line numbers."""
    path, data, offsets, _ = marker_file
    marker_lines = sorted({line_number_at(data, off) for off in offsets.values()})
    visited = []
    with Less(["-f", "-c", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys("/#M\n")
        while True:
            prompt = less.prompt()
            if prompt is None:
                break  # "Pattern not found"
            top, linenum, _ = prompt
            assert linenum == line_number_at(data, top)
            visited.append(linenum)
            assert less.keys("n")
            assert len(visited) <= len(marker_lines), "too many matches: %s" % visited
    assert visited == marker_lines[marker_lines.index(visited[0]):]


def test_matches_stay_highlighted_while_paging(marker_file):
    """After a search, every match on every screen is highlighted (prep_hilite covers the screen)."""
    path, data, offsets, _ = marker_file
    expected = screen_lines(data, COLS)
    index = line_index(expected)
    seen = 0
    with Less(["-f", "-c", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys("/#M\n") and less.keys("g")
        while True:
            top, eof = check_screen(less, expected, index)
            seen += check_highlighted(less, expected, top, data, offsets, len("#M"))
            if eof:
                break
            assert less.keys(" ")
        assert less.quit()
    assert seen >= len(offsets)


SHORT_LINES = b"".join(b"line %d\n" % i for i in range(60))


@pytest.mark.parametrize("line, keys", [
    (b"-" * (PIECE + 100) + b"#MARK" + b"-" * 300, ["G"] + ["10k"] * 5 + ["7k"]),
    (b"-" * 60 + b"#MARK" + b"-" * 2 * PIECE, ["3\x1b)", "10j", "10k"]),
    (b"#MARK" + b"x\b" * PIECE + b"end", ["G"] + ["10k"] * 5 + ["7k"]),
    (b"-" * 2 * PIECE + b"#MARK--", ["G", "61g", "\x1b}", "r"]),
    (b"-" * PIECE + b"#MARK--", ["-r\n", "g", "61g"]),
], ids=["wrapped", "shifted", "backspaces", "shifted_far", "raw"])
def test_match_in_a_long_line_stays_highlighted(tmp_path, line, keys):
    """
    A match is still highlighted after scrolling away and back:
      wrapped:     in a screen line in the second piece of its line.
      shifted:     in the first piece of a line shifted right (not with -S).
      backspaces:  at the start of a screen line which holds several pieces.
      shifted_far: in the last piece of a line shifted right (not with -S).
      raw:         in the second piece of a line shown with -r.
    """
    path = tmp_path / "long"
    path.write_bytes(SHORT_LINES + line + b"\n" + SHORT_LINES)
    # Without -c, which would draw each page from the top down (forw_line).
    with Less(["-f", PROMPT, str(path)], rows=10, cols=80) as less:
        for k in ["/#MARK\n"] + keys:
            assert less.keys(k)
        rows = [r for r, text in enumerate(less.lines()) if "#MARK" in text]
        assert rows, "#MARK isn't on the screen"
        col = less.lines()[rows[0]].index("#MARK")
        assert all(less.reversed_cells(rows[0])[col:col + 5])
        assert less.quit()


def test_caret_matches_only_at_line_starts(marker_file):
    """^ doesn't match where search_range cuts a long line into pieces (a marker is at one)."""
    path, data, offsets, _ = marker_file
    want = sorted(line_number_at(data, off) for off in offsets.values() if off == 0 or data[off - 1] == 0x0a)
    visited = []
    with Less(["-f", "-c", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys("/^#M\n")
        while less.prompt() is not None:
            visited.append(less.prompt()[1])
            assert less.keys("n")
            assert len(visited) <= len(want), "too many matches: %s" % visited
    assert visited == want


FOO_AT_CUT = b"-" * (PIECE - 3) + b"foo"
HIT_AT_CUT = b"-" * (PIECE - 9) + b"hit---foo"


@pytest.mark.parametrize("eol", [b"\n", b"\r\n", b""], ids=["lf", "crlf", "eof"])
@pytest.mark.parametrize("keys", ["/foo$\n", "G?foo$\n"], ids=["forward", "back"])
def test_dollar_matches_only_at_line_ends(tmp_path, keys, eol):
    """
    $ doesn't match where search_range cuts a long line into pieces (from its
    start going forward, or from its end, including a CR, going back), but
    does where the line ends, even if it ends exactly at a cut.
    """
    path = tmp_path / "cuts"
    tail = b"-" * (PIECE - eol.count(b"\r"))
    for text, matches in [(FOO_AT_CUT + tail, False), (FOO_AT_CUT, True), (FOO_AT_CUT * 2, True)]:
        data = b"first\n" + text + eol
        path.write_bytes(data)
        expected = screen_lines(data, COLS)
        with Less(["-f", "-c", PROMPT, str(path)], rows=ROWS, cols=COLS) as less:
            assert less.keys(keys)
            assert less.wait_for_text("Pattern not found", timeout=0.5) != matches
            assert less.dismiss_messages()
            if matches:
                top, _ = check_screen(less, expected, line_index(expected))
                cells = marker_cells(expected, top, ROWS - 1, len(b"first\n" + text) - 3, 3)
                assert cells and all(less.reversed_cells(row)[col] for row, col in cells)
            assert less.quit()


RESET = b"\x1b[0m"


@pytest.mark.parametrize("line, pattern, shown, highlighted", [
    (FOO_AT_CUT + RESET, "foo$", "foo", "foo"),
    (FOO_AT_CUT[2:] + RESET, "foo$", "foo", "foo"),
    (FOO_AT_CUT + RESET * 1000, "foo$", "foo", "foo"),
    (RESET * (PIECE // 4 - 1) + b"\x1b[00m", "^$", "", ""),
    (FOO_AT_CUT + b"\bo", "foo$", "foo", "foo"),
    (FOO_AT_CUT + b"\bX", "foo$", "foX", None),
    (FOO_AT_CUT + RESET + b"X", "foo$", "fooX", None),
    (HIT_AT_CUT, "hit|foo$", "hit---foo", "hitfoo"),
    (HIT_AT_CUT + RESET, "hit|foo$", "hit---foo", "hitfoo"),
    (HIT_AT_CUT + b"-" * PIECE, "hit|foo$", "hit---foo", "hit"),
    (FOO_AT_CUT + b"X", "fo(o$)?", "foo", "fo"),
    (FOO_AT_CUT + b"X", "-.*foo$", "fooX", None),
    (HIT_AT_CUT + b"X", "hit.*$|foo", "hit---foo", "foo"),
    (HIT_AT_CUT + b"X", "hit---foo$|foo", "hit---foo", "foo"),
    (FOO_AT_CUT + b"X", "\x131(foo$)|fo", "fooX", None),
    (FOO_AT_CUT, "\x131(foo$)|fo", "foo", "foo"),
    (FOO_AT_CUT + b"X", "fo(?=o$)", "fooX", None),
    (FOO_AT_CUT + RESET, "fo(?=o$)", "foo", "fo"),
    (FOO_AT_CUT + RESET, "foo(?!$)", "foo", None),
    (FOO_AT_CUT + b"X", "f\\Koo(?:$|)", "fooX", "oo"),
], ids=["color", "split_color", "many_colors", "only_colors", "bold", "overwritten", "color_then_text",
        "other_match", "other_match_color", "other_match_line_goes_on", "optional_dollar", "long_match",
        "match_inside", "short_match_inside", "subsearch", "subsearch_line_ends", "lookahead", "lookahead_line_ends",
        "negative_lookahead_line_ends", "match_start_reset"])
def test_dollar_at_a_cut(tmp_path, line, pattern, shown, highlighted):
    """
    Where search_range cuts a long line, $ matches if a search with -R ignores
    all that follows, and only then, as in a short line.
      line:        the long line.
      pattern:     what to search for (after ^S1: the first subpattern must match).
      shown:       the text around the cut, as less shows it.
      highlighted: the chars of it which are highlighted, or None if the pattern isn't found.
    """
    if "(?" in pattern and not has_pcre2():
        pytest.skip("POSIX patterns don't have lookaheads or \\K")
    if pattern.startswith("-.*") and not has_pcre2():
        pytest.skip("with POSIX, $ matches at a cut if the match is long")
    path = tmp_path / "cut"
    path.write_bytes(b"first\n" + line + b"\nlast\n")
    with Less(["-f", "-c", "-R", PROMPT, str(path)], rows=ROWS, cols=COLS) as less:
        assert less.keys("/" + pattern + "\n")
        if highlighted is None:
            assert less.lines()[-1].startswith("Pattern not found")
            return
        assert less.prompt() is not None and less.prompt()[1] == 2, less.lines()[-1]
        row = next(r for r, text in enumerate(less.lines()) if shown in text)
        col = less.lines()[row].index(shown)
        reverse = less.reversed_cells(row)[col:col + len(shown)]
        assert "".join(c for c, r in zip(shown, reverse) if r) == highlighted
        assert less.quit()


def test_dollar_does_not_match_where_a_screen_line_wraps(tmp_path):
    """A search back from a screen line inside a line doesn't take the end of the previous screen line for the line's end."""
    path = tmp_path / "wrapped"
    path.write_bytes(b"-" * 77 + b"foo" + b"X" * 80 * 30 + b"\n")
    with Less(["-a", "-c", PROMPT, str(path)], rows=10, cols=80) as less:
        assert less.keys("j") and less.prompt()[0] == 80
        assert less.keys("?foo$\n")
        assert less.lines()[-1].startswith("Pattern not found")
        assert less.keys("\r") and less.keys("?foo\n") and less.prompt()[0] == 0


# What comes before the price makes it slow to look for a word that ends with =
SLOW_PRICE = (b"x" * 60 + b" ") * (PIECE // 61 - 1) + b"price=$42" + b" " * PIECE


@pytest.mark.parametrize("line, pattern", [
    (b"x" * PIECE + b"z", "x+|foo$"),
    (b"price $" + b"x" * PIECE, "\\$x+"),
    (SLOW_PRICE, "[^ ]+=\\$[0-9]+"),
    (SLOW_PRICE, "[^ ]+=\\K\\$[0-9]+"),
], ids=["ends_at_cut", "literal_dollar", "slow", "slow_match_start_reset"])
def test_match_that_does_not_need_dollar_is_found(tmp_path, line, pattern):
    """A match in a long line is found even if it's hard to tell that it doesn't need the $ in the pattern."""
    if "\\K" in pattern and not has_pcre2():
        pytest.skip("POSIX patterns don't have \\K")
    path = tmp_path / "line"
    path.write_bytes(b"first\n" + line + b"\nlast\n")
    with Less(["-f", "-c", PROMPT, str(path)], rows=ROWS, cols=COLS) as less:
        assert less.keys("/" + pattern + "\n")
        assert less.prompt() is not None and less.prompt()[1] == 2, less.lines()[-1]
        assert less.quit()


@pytest.mark.parametrize("spaces, found", [(PIECE, False), (0, True)], ids=["spaces_follow", "ends_line"])
@pytest.mark.parametrize("keys", ["/[^ ]+$\n", "G?[^ ]+$\n"], ids=["forward", "back"])
def test_dollar_after_a_long_word_is_quick(tmp_path, keys, spaces, found):
    """
    Where search_range cuts a long word, [^ ]+$ doesn't match, and less doesn't
    find that out by trying each char of the word, which would take minutes.
      keys:   do the search.
      spaces: how many spaces follow the word.
      found:  whether the search finds the word (only at its end).
    """
    path = tmp_path / "word"
    path.write_bytes(b"first \n" + b"x" * (3 * PIECE) + b" " * spaces + b"\n \n")
    with Less(["-f", "-c", PROMPT, str(path)], rows=ROWS, cols=COLS) as less:
        assert less.keys(keys, timeout=20), "less didn't become idle"
        if not has_pcre2():
            pass  # With POSIX, $ matches at a cut if the match is long.
        elif found:
            assert less.prompt()[0] > 2.9 * PIECE
        else:
            assert less.lines()[-1].startswith("Pattern not found")


def test_search_does_not_wait_for_what_follows_a_match(tmp_path):
    """In a pipe that has paused, one more char is enough to see that $ doesn't match at a cut."""
    path = tmp_path / "start"
    path.write_bytes(b"line\n" * 30 + b"hit\n" + FOO_AT_CUT + b"X")
    # With -j8, only the first row of the long line fits below the match.
    with Less(["-j8", PROMPT], rows=10, cols=COLS, stdin_cmd="(cat %s; exec sleep 100)" % shlex.quote(str(path))) as less:
        assert less.keys("/hit|foo$\n")
        assert less.prompt() is not None, "less waits for more input"
        assert less.lines()[7].rstrip() == "hit"


@pytest.mark.parametrize("k", [2, 4, 5, 6])
def test_nth_match_counts_lines(marker_file, k):
    """k/#M goes to the k-th line with a match, however many pieces of a long line match."""
    path = marker_file[0]
    with Less(["-f", "-c", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys("/#M\n")
        for _ in range(k - 1):
            assert less.keys("n")
        want = less.prompt()[1]
    with Less(["-f", "-c", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys("%d/#M\n" % k)
        assert less.prompt()[1] == want


def test_caret_highlights_only_at_line_starts(marker_file):
    """After /^#M, a marker where a long line is cut into pieces isn't highlighted."""
    path, data, offsets, _ = marker_file
    at_cut = [m for m, off in offsets.items() if (off - data.rfind(b"\n", 0, off) - 1) % PIECE == 0 and data[off - 1] != 0x0a]
    assert at_cut, "the test file should have a marker at a piece boundary"
    expected = screen_lines(data, COLS)
    index = line_index(expected)
    with Less(["-f", "-c", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys("/^#M\n") and less.keys("g")
        seen = False
        while True:
            top, eof = check_screen(less, expected, index)
            for m in at_cut:
                for row, col in marker_cells(expected, top, less.rows - 1, offsets[m], 2):
                    seen = True
                    assert not less.reversed_cells(row)[col], "%s highlighted at row %d" % (m, row)
            if eof:
                break
            assert less.keys(" ")
        assert seen and less.quit()


def test_chopped_match_far_into_a_line_is_highlighted(marker_file):
    """With -S, a match more than a piece into a long line is shifted into view and highlighted."""
    path, data, offsets, _ = marker_file
    m = b"#M0008#"
    assert offsets[m] - data.rfind(b"\n", 0, offsets[m]) > PIECE
    with Less(["-f", "-c", "-S", PROMPT, path], rows=ROWS, cols=COLS) as less:
        assert less.keys("/" + m.decode() + "\n")
        rows = [r for r, line in enumerate(less.lines()) if m.decode() in line]
        assert rows, "%s isn't on the screen" % m
        col = less.lines()[rows[0]].index(m.decode())
        assert all(less.reversed_cells(rows[0])[col:col + len(m)]), "%s isn't highlighted" % m
        assert less.quit()


@pytest.mark.parametrize("options, line", [
    (["-g"], b"-" * 5000 + b"hit" + FOO_AT_CUT[5003:] + b"X" * PIECE),
    (["-g", "-S"], b"-" * 5000 + b"hit" + b"-" * 5000),
], ids=["dollar_at_a_cut", "chopped"])
def test_g_shows_the_match_found(tmp_path, options, line):
    """
    With -g, less shows and highlights the match that the search found, not
    another place in the line where it then looked for matches to highlight.
      options: options for less.
      line:    a long line; its first hit is the match.
    """
    path = tmp_path / "line"
    path.write_bytes(b"first\n" + line + b"\nlast\n")
    with Less(["-f", "-c", *options, PROMPT, str(path)], rows=10, cols=80) as less:
        assert less.keys("/hit|foo$\n", timeout=20)
        rows = [r for r, text in enumerate(less.lines()) if "hit" in text]
        assert rows, "hit isn't on the screen"
        col = less.lines()[rows[0]].index("hit")
        assert less.reversed_cells(rows[0])[col:col + 3] == [True] * 3
        assert less.quit()


@pytest.mark.parametrize("pattern, line", [
    ("hit|[^ ]+$", b"hit " + b"x" * 250000 + b" "),
    ("hit(.*$)?", b"hit" * (PIECE // 2)),
], ids=["slow_match", "many_matches"])
def test_highlighting_is_quick(tmp_path, pattern, line):
    """
    If it would take minutes to find all the matches in a line that is on the
    screen, less highlights only the first ones, and draws the screen quickly.
    """
    if not has_pcre2():
        pytest.skip("less can stop a match only with PCRE2")
    path = tmp_path / "line"
    path.write_bytes(b"first \n" + line + b"X\nlast\n")
    with Less(["-f", "-c", PROMPT, str(path)], rows=10, cols=80) as less:
        assert less.keys("/" + pattern + "\n", timeout=10), "less didn't become idle"
        assert less.lines()[0].startswith("hit")
        assert less.reversed_cells(0)[:3] == [True] * 3
        assert less.quit()


def test_pattern_too_large_for_callouts(tmp_path):
    """A pattern that is too large for PCRE2 with a callout before each of its items still works."""
    if not has_pcre2():
        pytest.skip("only PCRE2 has callouts")
    path = tmp_path / "line"
    path.write_bytes(b"first\n" + b"foobar" * 10 + b"\n")
    with Less(["-f", "-c", PROMPT, str(path)], rows=10, cols=80) as less:
        assert less.keys("/(foo|bar){1,2000}\n")
        assert less.prompt() is not None and less.prompt()[1] == 2, less.lines()[-1]
        assert less.quit()


@pytest.mark.parametrize("header", [0, 2], ids=["no-header", "header"])
def test_n_skips_only_headers_without_line_numbers(tmp_path, header):
    """
    With -n, less doesn't know line numbers, yet --no-search-headers skips
    only the header lines: n goes on to each later line with a match.
    """
    lines = [b"foo %d\n" % i if i <= 2 or i % 10 == 0 else b"line %d\n" % i for i in range(1, 201)]
    starts = [sum(map(len, lines[:i])) for i in range(len(lines))]
    # Each match is shown just below the header, so the top line is that many lines above it.
    want = [starts[i - header] for i, line in enumerate(lines) if line.startswith(b"foo") and i >= header]
    path = tmp_path / "foos"
    path.write_bytes(b"".join(lines))
    with Less(["-n", "--no-search-headers", "--header=%d" % header, "-c", PROMPT, str(path)], rows=24, cols=80) as less:
        assert less.keys("/foo\n")
        visited = []
        while True:
            prompt = less.prompt()
            if prompt is None:
                break  # "Pattern not found"
            visited.append(prompt[0])
            assert less.keys("n")
            assert len(visited) <= len(want), "too many matches: %s" % visited
    assert visited == want


def test_search_after_a_pipe_drops_the_header(tmp_path):
    """
    With -B, less keeps only the last 64 KB of a pipe, so by line 3200 it
    can no longer read the header lines; --no-search-headers still finds a
    match further on.
    """
    lines = [b"%s %05d %s\n" % (b"MATCH" if i == 3300 else b"line ", i, b"." * 60) for i in range(1, 10001)]
    path = tmp_path / "lines"
    path.write_bytes(b"".join(lines))
    with Less(["-B", "--header=2", "--no-search-headers", "-c", PROMPT], rows=24, cols=80, stdin_cmd="cat " + str(path)) as less:
        assert less.keys("3200g")
        assert less.keys("/MATCH\n")
        assert any(line.startswith("MATCH 03300") for line in less.lines()), "\n".join(less.lines())
        assert less.quit()
