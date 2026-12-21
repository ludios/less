# How to look for regressions against upstream

Build upstream's release that `prime` is based on and `prime` side by side, drive both with the same random files, options and keys through `tests/lessdrive.py`, and compare the screens, including reverse video. In December 2026 this covered everything the fork had changed since v715.

- Long-line bugs hide, because search reads lines in 256 KiB pieces (`SEARCH_PIECE` in `search.c`). Build a copy with `SEARCH_PIECE` set to 400 bytes, so that random lines of 400–3000 bytes cross piece boundaries all the time. Search for single characters, which can't span two pieces. This found the missing highlights that a33a1b8911a3 fixes.
- Compare without `-c` too: with it, `b` draws pages from the top down, so `back_line` drawing isn't tested.
- Run each differing session twice. On a busy machine, a screen may just not have been drawn yet.

## Differences from v715 that aren't regressions

- A `^M` or an incomplete UTF-8 character that doesn't fit at the end of a screen line starts the next one, instead of getting lost or split.
- Toggling `-S` partway down a wrapped line counts columns, not characters, so tabs come out right.
- An unknown line number shows as `?`, not `-1`.
- `--header=N` still shows the header of a file with fewer than N lines when a filter hides those lines.
- With `-J`, a mark shows only on the first screen line of its line; v715 repeats it on the others after a search.
- After a `^N` search (lines that don't match), v715 highlights only the first match in each line; the fork highlights the first in each piece.
- In a long line, `?pattern` shows a match in the last matching piece; v715 shows the first match in the line.

## Building on NixOS

`configure` needs ncurses:

	LDFLAGS="-L$(nix eval --raw nixpkgs#ncurses.outPath)/lib -Wl,-rpath,$(nix eval --raw nixpkgs#ncurses.outPath)/lib" CPPFLAGS="-I$(nix eval --raw nixpkgs#ncurses.dev.outPath)/include" ./configure

If those paths don't exist, run `nix build --no-link nixpkgs#ncurses nixpkgs#ncurses.dev` first. For a sanitizer build, put the `-fsanitize` flags in both `CFLAGS` and `LDFLAGS`. The tests with memory limits fail in a sanitizer build, and some others can run out of time.
