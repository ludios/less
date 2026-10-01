"""
Long operations on huge lines (a sparse file of NULs, a pipe of NULs):
^C must stop them promptly and leave less usable, and less must not use
much memory doing them.
"""
import pytest

from lessdrive import PROMPT, Less
from model import screen_lines
from screencheck import check_screen, line_index

GIB = 1 << 30
MAX_RSS_KB = 64 * 1024


@pytest.fixture(scope="module")
def huge_nul(tmp_path_factory):
    """A sparse 16 GiB file of NULs: one huge line."""
    path = tmp_path_factory.mktemp("huge") / "nul16g"
    with open(path, "wb") as f:
        f.truncate(16 * GIB)
    return str(path)


def interrupt_and_check(less):
    """
    Press ^C while less is busy, then check it becomes idle, shows a prompt
    (after dismissing any message), quits on q, and didn't use much memory.
      less: the running Less, which should be busy.
    """
    assert less.cpu_ticks() is not None
    less.interrupt()
    assert less.wait_idle(timeout=2), "still busy 2 s after ^C"
    if less.prompt() is None:
        assert less.keys("\r", timeout=2)  # Dismiss a message.
    assert less.prompt() is not None, "no prompt: %r" % less.lines()[-1]
    assert less.peak_rss_kb() < MAX_RSS_KB
    assert less.quit(), "q didn't quit"


@pytest.mark.parametrize("keys", ["/x\n", "G"], ids=["search", "end"])
def test_interrupt_on_huge_line(huge_nul, keys):
    with Less(["-f", "-n", PROMPT, huge_nul], rows=24, cols=80) as less:
        assert not less.keys(keys, timeout=1.5), "finished too soon to test"
        interrupt_and_check(less)


def test_interrupt_line_number_scan(huge_nul):
    """With -M, the total line count scans the whole file; ^C turns line numbers off."""
    with Less(["-f", huge_nul], rows=24, cols=80, env={"LESS": "-IMx4R"}, startup_timeout=1) as less:
        assert less.wait_for_text("Calculating line numbers", timeout=10)
        less.interrupt()
        assert less.wait_idle(timeout=2), "still busy 2 s after ^C"
        assert less.wait_for_text("Line numbers turned off", timeout=2)
        assert less.peak_rss_kb() < MAX_RSS_KB
        assert less.keys("q", timeout=2)  # Dismiss the message.
        assert less.quit(), "q didn't quit"


def test_interrupt_redraw_of_buffered_pipe():
    """Data from a pipe is kept in memory; redrawing from it must stop on ^C too."""
    with Less(["-n", "-f", PROMPT], rows=24, cols=80, stdin_cmd="head -c %d /dev/zero" % (256 << 20)) as less:
        assert not less.keys("G", timeout=1.5), "finished too soon to test"
        less.interrupt()
        assert less.wait_idle(timeout=2), "still busy 2 s after ^C"
        assert less.quit(), "q didn't quit"


def test_search_huge_line_memory(tmp_path):
    """Searching a 1 GiB line (to the end, without a match) needs little memory."""
    path = tmp_path / "nul1g"
    with open(path, "wb") as f:
        f.truncate(GIB)
    with Less(["-f", "-n", PROMPT, str(path)], rows=24, cols=80) as less:
        assert less.keys("/x\n", timeout=120)
        assert less.wait_for_text("Pattern not found", timeout=1)
        assert less.peak_rss_kb() < MAX_RSS_KB
        assert less.keys("\r") and less.quit()


@pytest.mark.xfail(strict=True, reason="with -S, ^C stops reading to the end of the line, but the redraw starts reading again (upstream issue #260)")
def test_interrupt_chopped_huge_line(huge_nul):
    with Less(["-f", "-n", "-S", PROMPT, huge_nul], rows=24, cols=80, startup_timeout=1) as less:
        interrupt_and_check(less)


def test_interrupt_end_of_endless_pipe():
    """G on an endless pipe, then ^C: G is cancelled, rather than going to wherever reading stopped."""
    with Less(["-n", "-f", PROMPT], rows=24, cols=80, stdin_cmd="cat /dev/zero") as less:
        assert not less.keys("G", timeout=1.5), "finished too soon to test"
        less.interrupt()
        assert less.wait_idle(timeout=2), "still busy 2 s after ^C"
        if less.prompt() is None:
            assert less.keys("\r")  # Dismiss a message.
        assert less.prompt()[0] == 0
        assert less.quit(), "q didn't quit"


def test_interrupt_scrolling_keeps_screen_lines_whole(files):
    """^C during a long scroll through a pipe's data (in memory) mustn't leave a screen line cut short."""
    path, data = files["long_lines"]
    expected = screen_lines(data, 80)
    index = line_index(expected)
    with Less(["-f", "-c", PROMPT], rows=24, cols=80, stdin_cmd="cat " + path) as less:
        assert less.keys("G") and less.keys("g")
        assert not less.keys("%dj" % (len(expected) - 30), timeout=0.5), "finished too soon to test"
        less.interrupt()
        assert less.wait_idle(timeout=2), "still busy 2 s after ^C"
        less.keys("\x0c")
        check_screen(less, expected, index)
        for _ in range(3):
            assert less.keys("j")
            check_screen(less, expected, index)
        assert less.quit()


def test_interrupt_cancels_filter(tmp_path):
    """^C while filtering (&) stops it and cancels the filter."""
    path = tmp_path / "numbers"
    with open(path, "w") as f:
        f.writelines("%d\n" % i for i in range(1, 20000001))
    with Less(["-c", PROMPT, str(path)], rows=24, cols=80) as less:
        assert not less.keys("&no such line\n", timeout=1.5), "finished too soon to test"
        less.interrupt()
        assert less.wait_idle(timeout=2), "still busy 2 s after ^C"
        less.keys("\x0c")
        assert less.lines()[0].strip() == "1", less.lines()[:2]
        assert less.quit(), "q didn't quit"
