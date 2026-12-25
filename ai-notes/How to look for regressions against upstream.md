# How to look for regressions against upstream

Build upstream's release that `prime` is based on and `prime` side by side, drive both with the same random files, options and keys through `tests/lessdrive.py`, and compare the screens, including reverse video. In December 2026 this covered everything the fork had changed since v715.

- Long-line bugs hide, because search reads lines in 256 KiB pieces (`SEARCH_PIECE` in `search.c`). Build a copy with `SEARCH_PIECE` set to 400 bytes, so that random lines of 400–3000 bytes cross piece boundaries all the time. Search for single ASCII characters, which can't span two pieces (a UTF-8 character can), also in lookaheads and groups: `a(?!$)|b$`, `(a$)|[ab]`. This found the missing highlights that a33a1b8911a3 and f6b347de3e6e fix. Compare it with a copy whose `SEARCH_PIECE` is larger than any line, too: apart from the differences and limits listed below, both must show the same. If they don't, see whether a 400-byte build of the older code shows the same as the new one: then the difference isn't new.
- A screen line can hold far more bytes than columns, or start far before what it shows. When changing `prep_hilite` or its callers, try lines full of backspaces or color sequences (`-R`), lines shifted right with and without `-S`, and `-r`, and scroll back as well as forward. a33a1b8911a3 passed the tests it came with, and still lost highlights in lines full of backspaces, lines full of color sequences, and lines shifted right without `-S`.
- Time slow patterns, too, with PCRE2 (which nixpkgs uses; `configure` picks POSIX by itself, so give it `--with-regex=pcre2`): `/\S+$` in a line that is one long word (1 MiB of base64), alone and with a space after it. Before ac740d88a32e, that hung less, and no test noticed. Give the file a first line that doesn't match, or the search stops there.
- Search in a pipe whose writer has paused, too: a search mustn't read further than its result needs.
- Compare without `-c` too: with it, `b` draws pages from the top down, so `back_line` drawing isn't tested.
- Run each differing session twice. On a busy machine, a screen may just not have been drawn yet.

## Differences from v715 that aren't regressions

- A `^M` or an incomplete UTF-8 character that doesn't fit at the end of a screen line starts the next one, instead of getting lost or split.
- Toggling `-S` partway down a wrapped line counts columns, not characters, so tabs come out right.
- An unknown line number shows as `?`, not `-1`.
- `--header=N` still shows the header of a file with fewer than N lines when a filter hides those lines.
- With `-J`, a mark shows only on the first screen line of its line; v715 repeats it on the others after a search.
- After a `^N` search (lines that don't match), v715 highlights only the first match in each line; the fork highlights the first in each piece. Likewise, `-g` highlights only the matches in the piece that the search found.
- In a long line, `?pattern` shows a match in the last matching piece; v715 shows the first match in the line.
- With `--no-search-header-lines` and a header that starts partway into a long line, v715 still highlights matches in the header; the fork doesn't.

## Known limits of searching in pieces

In a line longer than 256 KiB, a match that spans two pieces isn't found, and `\A`, `\b`, `\>`, `\z` and `\Z` can match at a cut.

`$` doesn't match at a cut, unless less was built with a regex library other than GNU, POSIX, PCRE or PCRE2. `match_piece` matches each piece both with and without `$` at its end, and looks at what follows the piece only if the results differ. The match without `$` has limits (see `match_pattern1`), because it can be very slow. Both limits can hide a match in a piece whose line goes on:

- PCRE2 gets 20 ms of CPU time, and then the piece counts as not matching: `/hit|\S+$` can miss a `hit` in a long word.
- With POSIX, a match that is longer than 2 KiB and reaches the cut counts as needing `$`.
- GNU and PCRE don't have a limit, so `/\S+$` in a long word can still take minutes.

`piece_ends_line` doesn't notice that backspaces after a cut erase text before it (`foo` + cut + `X\b`), and it gives up after about 256 KiB of ignored bytes.

## Slow patterns

`\S+$` takes time quadratic in the length of a word that has a space after it (18 s for 200 KiB), in v715 too. `MARK(.*$)?` is slow in a long line full of `MARK`. With PCRE2, ^C stops a slow match (`abort_callout` in `pattern.c`), and then `prep_hilite` doesn't highlight anything until the next search (unless a `&` filter is on), or the redraw would start the slow match again. `pcre2_set_match_limit` doesn't help, because PCRE2 counts from zero again at each start. `pcre2_set_offset_limit` would, but then each call looks for the pattern's first char again.

## Building on NixOS

`configure` needs ncurses:

	LDFLAGS="-L$(nix eval --raw nixpkgs#ncurses.outPath)/lib -Wl,-rpath,$(nix eval --raw nixpkgs#ncurses.outPath)/lib" CPPFLAGS="-I$(nix eval --raw nixpkgs#ncurses.dev.outPath)/include" ./configure

If those paths don't exist, run `nix build --no-link nixpkgs#ncurses nixpkgs#ncurses.dev` first. For a sanitizer build, put the `-fsanitize` flags in both `CFLAGS` and `LDFLAGS`. The tests with memory limits fail in a sanitizer build, and some others can run out of time.
