"""
A model of how less displays a file in its default (wrapping) mode:
the text of each screen line, and the byte offset where it starts.

It covers what the test files use: printable ASCII, control characters,
ESC, tabs, CRs, UTF-8 (including 2-column characters), and bytes which
aren't valid UTF-8.  It assumes LANG=C.UTF-8 and default options
(apart from -N, -c, the prompt and -+R, which lessdrive sets).
"""
import unicodedata

TABSTOP = 8
LINENUM_WIDTH = 7


def utf8_char(data, i):
    """
    Decode the UTF-8 character starting at a byte.
      data: bytes.
      i:    offset of the first byte.
    Returns (character, number of bytes), or None if it's not valid UTF-8.
    """
    lead = data[i]
    if 0xc2 <= lead <= 0xdf:
        n = 2
    elif 0xe0 <= lead <= 0xef:
        n = 3
    elif 0xf0 <= lead <= 0xf4:
        n = 4
    else:
        return None
    try:
        return (data[i:i+n].decode("utf-8"), n)
    except UnicodeDecodeError:
        return None


def line_units(data, start, end):
    """
    Split one line into the units less displays.
      data:  the file's contents.
      start: offset of the line's first byte.
      end:   offset of the newline ending the line, or len(data).
    Returns a list of (offset, text, width).  A tab is ("\\t", 0):
    its width depends on where it lands.
    """
    units = []
    i = start
    while i < end:
        b = data[i]
        if b == 0x0d:
            # A run of CRs shows as one ^M, or not at all at the end of a line.
            run_end = i
            while run_end < end and data[run_end] == 0x0d:
                run_end += 1
            if run_end < end:
                units.append((i, "^M", 2))
            i = run_end
            continue
        if b == 0x09:
            units.append((i, "\t", 0))
        elif b == 0x1b:
            units.append((i, "ESC", 3))
        elif b < 0x20 or b == 0x7f:
            units.append((i, "^" + chr(b ^ 0x40), 2))
        elif b < 0x80:
            units.append((i, chr(b), 1))
        else:
            ch = utf8_char(data, i)
            if ch is not None and i + ch[1] <= end:
                wide = unicodedata.east_asian_width(ch[0]) in ("W", "F")
                units.append((i, ch[0], 2 if wide else 1))
                i += ch[1]
                continue
            units.append((i, "<%02X>" % b, 4))
        i += 1
    return units


def wrap_line(units, line_start, width):
    """
    Lay out one line's units on screen lines.
      units:      from line_units.
      line_start: offset of the line's first byte.
      width:      columns available for the text.
    Returns a list of (offset, text, columns) for each screen line,
    text unpadded.
    """
    assert width >= TABSTOP
    rows = []
    row_offset = line_start
    text = ""
    col = 0
    i = 0
    while i < len(units):
        offset, t, w = units[i]
        if t == "\t":
            n = TABSTOP - col % TABSTOP
            if col + n > width:
                # The tab fills this screen line, then is shown
                # again in full at the start of the next one.
                rows.append((row_offset, text + " " * (width - col), width))
                row_offset, text, col = offset, "", 0
                continue
            t, w = " " * n, n
        elif col + w > width:
            rows.append((row_offset, text, col))
            row_offset, text, col = offset, "", 0
        text += t
        col += w
        i += 1
    rows.append((row_offset, text, col))
    return rows


def screen_lines(data, cols, numbers=False):
    """
    Return every screen line less shows for a file, in order.
      data:    the file's contents (bytes).
      cols:    the terminal width.
      numbers: whether line numbers are shown (-N).
    Returns a list of (offset, text): offset is the byte offset the screen
    line starts at; text is padded with spaces to cols columns.  (As in
    pyte's Screen.display, a 2-column character is one character of text.)
    """
    lines = []
    pos = 0
    linenum = 1
    while pos < len(data):
        nl = data.find(b"\n", pos)
        end = nl if nl >= 0 else len(data)
        prefix = "%*d " % (LINENUM_WIDTH, linenum) if numbers else ""
        width = cols - len(prefix)
        for offset, text, used in wrap_line(line_units(data, pos, end), pos, width):
            lines.append((offset, prefix + text + " " * (width - used)))
        pos = end + 1
        linenum += 1
    return lines


def line_starts(data):
    """
    Return the byte offset of the start of each line of a file
    (not counting the end of the file after a final newline).
    """
    return [0] + [i + 1 for i, b in enumerate(data) if b == 0x0a and i + 1 < len(data)]


def line_number_at(data, offset):
    """
    Return the number of the line containing a byte offset.
      data:   the file's contents.
      offset: a byte offset.
    """
    return data.count(b"\n", 0, offset) + 1


def column_at(data, offset):
    """
    Return the display column of a byte within its line, without wrapping
    (as with -S).
      data:   the file's contents.
      offset: a byte offset; it must start a unit (a character, or the
              first of a run of CRs).
    """
    start = data.rfind(b"\n", 0, offset) + 1
    col = 0
    for unit_offset, _, width in line_units(data, start, offset):
        if unit_offset >= offset:
            break
        col += TABSTOP - col % TABSTOP if width == 0 else width
    return col


def chopped_text(data, offset, width):
    """
    Return the text less shows (with -S) from a byte to the right,
    for the units which fit in width columns.
      data:   the file's contents.
      offset: a byte offset at the start of a unit.
      width:  the number of columns.
    """
    end = data.find(b"\n", offset)
    end = len(data) if end < 0 else end
    col = column_at(data, offset)
    start_col = col
    text = ""
    for unit_offset, t, w in line_units(data, data.rfind(b"\n", 0, offset) + 1, end):
        if unit_offset < offset:
            continue
        if w == 0:
            w = TABSTOP - col % TABSTOP
            t = " " * w
        if col + w - start_col > width:
            break
        text += t
        col += w
    return text
