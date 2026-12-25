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

In a line longer than 256 KiB, a match that spans two pieces isn't found, and what the pattern says about the text around a match is wrong at a cut: `\A`, `\b`, `\B`, `\>`, `\z`, `\Z`, and lookaheads such as `foo(?!X)`.

`$` doesn't match at a cut. If a match is found with a pattern that contains `$`, `match_piece` looks for a match again without letting `$` match at the cut, from where the first match started. If that finds something else, it looks at what follows the piece. This has limits:

- `foo(?!$)` isn't found at a cut.
- With PCRE2, looking again may take only as much work as reading the piece 64 times (`CUT_WORK`): `/hit|\S+$` can miss a `hit` in a long word. After that, a match that ends before the cut counts as not needing `$`.
- With POSIX, `$` does match at a cut if the match is longer than 2 KiB.
- With GNU and PCRE, only a match with the same start counts: `/hit.*$|foo` can miss a `foo` that comes after a `hit`.
- The other libraries always let `$` match at a cut.

`piece_ends_line` doesn't understand backspaces after a cut that erase more than the last character before it, or that erase what follows the cut (`foo` + cut + `X\b`). It also gives up after about 256 KiB of ignored bytes.

If you give a search another limit, don't let it say that there is no match when it has only given up. A limit of 20 ms of CPU time (4f89ee18314a) lost matches of ordinary patterns, depending on how fast the machine was.

## Slow patterns

`\S+$` takes time quadratic in the length of a word that has a space after it (18 s for 200 KiB), in v715 too. With PCRE2, ^C stops a slow match (`abort_callout` in `pattern.c`), and highlighting stops by itself after some work (`HILITE_WORK`), or it would start the slow match again at each redraw. So, in a line where a slow pattern matches very often, only the first matches are highlighted.

`abort_callout` counts the work because PCRE2 calls it before each item of the pattern (`PCRE2_AUTO_CALLOUT`). Searches in short lines take about as long as without that for most patterns, but up to 1.7 times as long for some that try many items at each character. `pcre2_set_match_limit` can't limit the time that `\S+$` takes, because PCRE2 counts from zero again at each start.

## Building on NixOS

`configure` needs ncurses:

	LDFLAGS="-L$(nix eval --raw nixpkgs#ncurses.outPath)/lib -Wl,-rpath,$(nix eval --raw nixpkgs#ncurses.outPath)/lib" CPPFLAGS="-I$(nix eval --raw nixpkgs#ncurses.dev.outPath)/include" ./configure

If those paths don't exist, run `nix build --no-link nixpkgs#ncurses nixpkgs#ncurses.dev` first. For a sanitizer build, put the `-fsanitize` flags in both `CFLAGS` and `LDFLAGS`. The tests with memory limits fail in a sanitizer build, and some others can run out of time.
