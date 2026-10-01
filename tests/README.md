# Model-based tests for less

These tests run less in a pseudo-terminal, emulated by
[pyte](https://github.com/selectel/pyte), and compare what it shows with
what it should show. Upstream's `lesstest` replays recorded sessions;
these tests check properties instead:

- `test_paging.py` pages forward and back through files with control
  characters, tabs, CRs, UTF-8 (including invalid bytes and 2-column
  characters), lines of exactly the screen width, very long lines, and
  no final newline. It checks every screen against `model.py`, so no
  part of any line can go missing, appear twice, or appear in the wrong
  place.
- `test_search.py` searches forward and back for markers in awkward
  places: line starts and ends, before a CR, at EOF without a newline,
  and around the 256 KiB pieces that long lines are searched in. It
  checks that each match is on screen and highlighted.
- `test_linenum.py` moves around (Ng, N%, G, scrolling) in files and
  pipes, and checks the line numbers less reports against the file.
- `test_chop.py` toggles -S partway down a wrapped long line (with
  control characters, tabs, CRs, wide and invalid UTF-8) and checks
  that the same text stays at the top left.
- `test_interrupt.py` checks that ^C stops long operations on a sparse
  16 GiB line of NULs, on a pipe, and while filtering, and that less
  stays usable and small.
- `test_prompt.py` checks that file names in the prompt can't send
  escape sequences to the terminal.
- `test_devices.py` opens devices with no real size: `/dev/null` (every
  command leaves less at the empty file's end) and `/dev/zero` (the
  first screen, ^C during endless searches, G and F, and bounded memory
  with -B).

`model.py` describes how less lays out text in wrapping mode with
LANG=C.UTF-8 and default options, except that -R is off (`LESS=-+R`, unless
a test sets LESS). The prompt `-Ps[%bt %lt ?e1:0.]` tells
the tests where the top screen line starts in the file.

Run from the top of the tree, after building less (with network access
the first time, so that uv can fetch pytest and pyte):

    uv run --with pytest --with pyte pytest tests

Set `LESS_BIN` to test another less binary. `ASAN_OPTIONS` and
`UBSAN_OPTIONS` are passed on to less, for testing a sanitizer build
(e.g. `ASAN_OPTIONS=detect_leaks=0:log_path=/tmp/asan`). A full run takes
about 7 minutes; add `-k paging`, `-k search` and so on to run a part.
