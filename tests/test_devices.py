"""
Devices with no real size, which less needs -f to open: /dev/null, an
ordinary empty file to less; and /dev/zero, endless NULs, which less
can't trust the size of, so it keeps all it reads in memory, as for a
pipe, unless -B limits the buffers.
"""
import pytest

from lessdrive import MAX_RSS_KB, PROMPT, Less
from model import screen_lines

ROWS, COLS = 24, 80
EMPTY_SCREEN = ["~".ljust(COLS)] * (ROWS - 1)


def interrupt(less):
    """
    Press ^C while less is busy, and check that it stops.
      less: the running Less, which should be busy.
    """
    assert less.cpu_ticks() is not None
    less.interrupt()
    assert less.wait_idle(timeout=2), "still busy 2 s after ^C"


def test_dev_null_needs_f():
    with Less(["/dev/null"], rows=ROWS, cols=COLS) as less:
        assert less.wait_for_text("/dev/null is not a regular file (use -f to see it)", timeout=2)


@pytest.mark.parametrize("keys", ["", "G", "g", "/x\n", "?x\n", "=", "50%", "10g", "-N", "-S", "F"],
    ids=["start", "G", "g", "search", "search-back", "info", "percent", "goto-line", "-N", "-S", "follow"])
def test_dev_null(keys):
    """/dev/null is an empty file: after any command, less shows nothing, at EOF."""
    with Less(["-f", "-c", PROMPT, "/dev/null"], rows=ROWS, cols=COLS) as less:
        if keys == "F":
            assert less.keys("F") and less.wait_for_text("Waiting for data", timeout=2)
            interrupt(less)
        elif keys:
            assert less.keys(keys), "less didn't become idle after %r" % keys
        assert less.dismiss_messages()
        assert less.prompt() == (0, None, True)
        assert less.lines()[:ROWS - 1] == EMPTY_SCREEN
        assert less.quit()


@pytest.mark.parametrize("pipe", [False, True], ids=["file", "pipe"])
def test_dev_null_with_long_prompt(pipe):
    """The same with LESS=-IMx4R (-M's prompt counts lines), from the file or a pipe."""
    args = [] if pipe else ["-f", "/dev/null"]
    with Less(args, rows=ROWS, cols=COLS, env={"LESS": "-IMx4R"}, stdin_cmd="cat /dev/null" if pipe else None) as less:
        for keys in ["G", "g", "/x\n", "=", "-N", "10g"]:
            assert less.keys(keys), "less didn't become idle after %r" % keys
            assert less.dismiss_messages()
            assert "byte 0/0 (END)" in less.lines()[-1], less.lines()[-1]
        assert less.quit()


@pytest.mark.parametrize("env", [{}, {"LESS": "-IMx4R"}], ids=["default", "IMx4R"])
def test_dev_zero_first_screen(env):
    """The first screen of /dev/zero is NULs, shown as ^@; less shows it and waits, small."""
    want = [text for _, text in screen_lines(b"\0" * (COLS * ROWS), COLS)[:ROWS - 1]]
    with Less(["-f", "-c", "/dev/zero"], rows=ROWS, cols=COLS, env=env, startup_timeout=10) as less:
        assert less.wait_idle(timeout=1), "still busy after starting"
        assert less.lines()[:ROWS - 1] == want
        assert less.peak_rss_kb() < MAX_RSS_KB
        assert less.quit()


@pytest.mark.parametrize("keys", ["/x\n", "G", "F"], ids=["search", "end", "follow"])
def test_dev_zero_interrupt(keys):
    """Searching, going to the end and following /dev/zero never finish; ^C stops them."""
    long_prompt = "-PM" + PROMPT[len("-Ps"):]  # -M shows the long prompt.
    with Less(["-f", "-IMx4R", long_prompt, "/dev/zero"], rows=ROWS, cols=COLS) as less:
        # Not long: until ^C, less keeps all it reads from the device.
        assert not less.keys(keys, timeout=0.5), "finished too soon to test"
        interrupt(less)
        assert less.dismiss_messages()
        assert less.lines()[0].startswith("^@^@"), less.lines()[0]
        assert less.quit(), "q didn't quit"


@pytest.mark.parametrize("numbers", [[], ["-n"]], ids=["numbers", "no-numbers"])
@pytest.mark.parametrize("keys", ["/x\n", "G"], ids=["search", "end"])
def test_dev_zero_bounded_with_B(keys, numbers):
    """
    With -B and room for a search piece (-b1024), /dev/zero keeps going in
    little memory.  Having read past the data on the screen, which -B
    discards, less can't redraw it ("Cannot seek to that file position"),
    and its prompt says the position and line number are unknown.
    """
    with Less(["-f", "-B", "-b1024", PROMPT] + numbers + ["/dev/zero"], rows=ROWS, cols=COLS) as less:
        assert not less.keys(keys, timeout=3), "finished too soon to test"
        interrupt(less)
        assert less.peak_rss_kb() < MAX_RSS_KB
        assert less.dismiss_messages()
        assert less.prompt() == (None, None, False), less.lines()[-1]
        assert less.quit(), "q didn't quit"


@pytest.mark.xfail(strict=True, reason="-B's default 64 KB of buffers can't hold a 256 KB search piece, so search can't reread a long line from a device or pipe, and says Pattern not found")
def test_dev_zero_search_with_default_B():
    with Less(["-f", "-n", "-B", PROMPT, "/dev/zero"], rows=ROWS, cols=COLS) as less:
        assert not less.keys("/x\n", timeout=3), "the search should still be going"
