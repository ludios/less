"""
The prompt shows file names with control characters made visible,
so that a file name can't send commands to the terminal.
"""
from lessdrive import Less


def test_next_file_name_is_escaped(tmp_path):
    first = tmp_path / "first"
    first.write_text("one line\n")
    # OSC 52 asks the terminal to set the clipboard.
    nasty = tmp_path / "next\x1b]52;c;aGk=\x07file"
    nasty.write_text("two\n")
    with Less([str(first), str(nasty)], rows=10, cols=200) as less:
        prompt = less.lines()[-1]
        assert "Next: " in prompt, prompt
        assert "ESC]52;c;aGk=^Gfile" in prompt, prompt
        assert less.quit()
