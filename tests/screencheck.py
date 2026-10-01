"""
Compare what less shows with what the model says it should show.
"""


def line_index(expected):
    """
    Map byte offsets to screen lines.
      expected: model.screen_lines() for a file.
    Returns {offset: index into expected of the screen line starting there}.
    """
    index = {}
    for i, (offset, _) in enumerate(expected):
        index.setdefault(offset, i)
    return index


def check_screen(less, expected, index):
    """
    Check that the screen shows the screen lines the model expects,
    starting with the one the prompt says is at the top.
      less:     the running Less, using lessdrive.PROMPT.
      expected: model.screen_lines() for the file.
      index:    line_index(expected).
    Returns the index in expected of the top screen line, and whether less is at EOF.
    """
    prompt = less.prompt()
    assert prompt is not None, "no prompt: %r" % less.lines()[-1]
    top, _, eof = prompt
    assert top in index, "top screen line starts at %d, which isn't a screen line start" % top
    i = index[top]
    want = [text for _, text in expected[i:i + less.rows - 1]]
    want += ["~".ljust(less.cols)] * (less.rows - 1 - len(want))
    got = less.lines()[:less.rows - 1]
    for row, (g, w) in enumerate(zip(got, want)):
        assert g == w, "screen line %d (top offset %d):\n got  %r\n want %r" % (row, top, g, w)
    return i, eof
