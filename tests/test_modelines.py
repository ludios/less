"""
--modelines: options in a vim-style modeline are applied,
and looking for them in a huge line doesn't need much memory.
"""
from lessdrive import Less


def test_modeline_sets_tabstop(tmp_path):
    path = tmp_path / "modeline"
    path.write_bytes(b"# vim: set ts=4:\na\tb\n")
    with Less(["-c", "--modelines=2", str(path)], rows=10, cols=80) as less:
        assert less.lines()[1].rstrip() == "a   b", less.lines()[:2]
        assert less.quit()


def test_modelines_on_huge_line_memory(tmp_path):
    path = tmp_path / "huge"
    with open(path, "wb") as f:
        f.write(b"x" * (8 << 20) + b"\nvim: set ts=4:\na\tb\n")
    with Less(["-c", "--modelines=3", str(path)], rows=10, cols=80) as less:
        assert less.peak_rss_kb() < 16 * 1024
        assert less.keys("G")
        assert less.lines()[-2].rstrip() == "a   b", less.lines()[-3:]
        assert less.quit()
