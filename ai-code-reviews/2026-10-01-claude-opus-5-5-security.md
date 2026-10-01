<!-- Model-output: Claude Opus 5.5 -->
# Security review of less at ea6c4ad, by Claude Opus 5.5 (security sub-reviewer)

This is the report of the security sub-reviewer that the Opus 5.5 reviewer spawned for
[2026-10-01-claude-opus-5-5.md](2026-10-01-claude-opus-5-5.md). It finished after that review was
written, so the review's "Security" section doesn't include it, and its claim that the sub-reviewer
"stalled and never reported" is out of date. Where this report says "yours", it means a finding
already in that review: the `shell_unquote` overrun is U4 there, and `LESSMSG` is S1.

I found three new issues beyond the ones you already have, and the worst lets file content get arbitrary terminal escapes past `-R`. All line numbers are at ea6c4ad, checked in `/tmp/less-review-sec`; the original repo's HEAD has since moved to ccdbc00. Builds were done in `/tmp/less-review-sec`, with an ASan/UBSan copy in `/tmp/less-review-san`. Nothing in the repo was modified.

## Findings

### 1. File content can smuggle any escape sequence through `-R` by hiding it inside an OSC string — HIGH
- **Where:** `line.c:784-803` (`ansi_step2`, states `OSC8_URI`/`OSC_STRING` and `OSC8_URI_CSI`/`OSC_STRING_CSI`).
- **What's wrong:** inside an OSC 8 link (or any OSC type allowed by `LESSANSIOSCALLOW`), less treats an ESC that isn't followed by `\` as ordinary string content. It keeps going until BEL or ESC `\`, then sends the whole run to the terminal raw. Real terminal parsers end the OSC string at that ESC, so whatever follows runs as a fresh sequence.
- **Scenario:** a file containing `ESC]8;;http://x ESC]52;c;ZXZpbA== BEL ESC]8;;http://y ESC[2J ESC]0;TITLE ESC\`, viewed with `less -R`. That includes git's default `LESS=FRX`, so commit text that reaches less raw would work.
- **CONFIRMED.** The pty capture shows the bytes reach the terminal unmodified. In tmux 3.7b with `set-clipboard on`, the paste buffer became `"evil"` (OSC 52), the pane title became `TITLE`, and the screen was cleared. As a control, a bare OSC 52 or OSC 0 on its own is stripped as expected. Scripts are in `/tmp/secrev/` (`runpty.py`, `tmuxtest.sh`, `osc2.txt`, `ctl.txt`).
- **Fix:** in `*_CSI` states, if `ch != '\\'`, return `ANSI_ERR` instead of going back to string mode. In the string states, also return `ANSI_ERR` for C0 controls other than BEL/ESC (at least CAN 0x18 and SUB 0x1a, which also abort sequences in terminals).

### 2. An overflowing OSC type number wraps to 8, so an arbitrary OSC passes `-R` — MEDIUM (impact depends on the terminal)
- **Where:** `line.c:767-769`.
- **What's wrong:** `otype` is `unsigned`, and `HAVE_STDCKDINT_H=1`, so `ckd_mul` stores the wrapped value. `858993460*10` wraps to 8, the state becomes `OSC_STRING` with `otype==8`, and `valid_osc_type` accepts it.
- **CONFIRMED:** `ESC]8589934600;PAYLOAD BEL` is passed raw (pty capture, `/tmp/secrev/osc.txt`).
- **Terminal impact is PLAUSIBLE, not tested:** a terminal that parses the number with 32-bit truncation would see a type of the attacker's choosing. For example, st uses `atoi`, which truncates `8589934600589934644` to 52 (clipboard write).
- **Fix:** on overflow, return `ANSI_ERR` straight away.

### 3. Additions to your shell_unquote trailing-backslash overrun (`filename.c:91`)
- **Reachable from plain `LESSSECURE=1`: CONFIRMED with ASan.**
  - `opt__T` (`optfunc.c:384-401`) has no `secure_allow(SF_TAGS)` check. `-T` can be changed at runtime.
  - In secure mode, `lglob` returns the `fexpand` output unchanged, sized exactly to the string.
  - Typing `-T` then `xxxxxxxxxxxxxxxxxxxxxxx\` and Enter gives a heap-buffer-overflow READ at `filename.c:88`, just past a 25-byte region allocated by `fexpand`. The code then keeps writing into `name` for as long as the bytes read are nonzero.
  - So a user restricted by LESSSECURE can corrupt the heap. Also add the missing `SF_TAGS` check to `opt__T`.
- **Second trigger, from untrusted filenames: the truncation is CONFIRMED, the overrun on this path is only PLAUSIBLE.**
  - `lessecho` escapes `\n` with a backslash, but `readfd` (`filename.c:581`) stops at the first `\n`. The glob list is cut off and ends in a lone `\`.
  - With a file named `aaaa…\nb` in the directory, `:e *` dropped every later name and tried to open `aaaa…` (the wrong file).
  - ASan stayed quiet here because the buffer `readfd` returns happened to have zeroed spare bytes after the terminator. It would overrun only when that buffer is exactly full.
  - Fix: have `lessecho` quote any argument containing `\n` (as `must_quote` does on the less side).

### 4. Over-read in `${VAR/pat/repl}` expansion when the pattern ends in a backslash — LOW (needs control of the lesskey file or `LESSKEY_CONTENT`)
- **Where:** `evar.c:106`.
- **What's wrong:** if the pattern ends in `\`, `evar_match` skips that backslash and compares against the pattern's terminating NUL. It then steps past the NUL in both the pattern and the value, and `add_evar` (`evar.c:143`) reads past the end of `evar2`.
- **CONFIRMED with ASan:** `XV=abx LESSKEY_CONTENT='#env;FOO = ${XV/x\\'` gives a heap-buffer-overflow READ in `add_evar`.
- **Fix:** in `evar_match`, only skip `\` when `pat[1] != '\0'`.

## Checked and found fine
- **`shell_quote`/`shell_quoten`:** newlines are wrapped in quotes; quote characters are escaped or rejected.
- **LESSOPEN/LESSCLOSE:** `num_pct_s` rejects any `%` escape other than `%s`; filenames are quoted; buffer sizes are adequate; `|`/`||`/`-` prefixes are handled correctly.
- **`v` editor:** the default `LESSEDIT` uses `%g`, which is quoted.
- **OSC 8 open:** the URI is quoted with `shell_quoten`. It can't contain ESC or BEL (`uri_end` stops at the first ESC). The default handler is prefixed with `-`, so the command isn't echoed. `less-osc8-open.sh` uses `--` and quotes its arguments.
- **Secure-mode gates present:** `!`, `#`, `|`, `v`, `:e`, `-o`/`-O`, `-t`, `--lesskey-src`/`--lesskey-content` (gated in `lesskey_text`), history read/write, OSC 8 open by key and by mouse, LESSOPEN/LESSCLOSE, TAB completion, SIGTSTP. The only gaps are `-T` (above) and LESSMSG (yours).
- **Error messages:** `less_printf %s` goes through `prchar`/`prutfchar`, so filenames in error messages are rendered printable. C1 controls (0x7f-0x9f) are in the ubin table. `%f`/`%F` in prompts use the printable path.
- **`lesskey_parse.c`:** `tstr` (`\k` `seq_buf` size, octal parsing, trailing `\` or `^`), line-length bounds in `parse_lesskey_content`, and the `xbuf_pop` underflow guard are all fine.
- **`decode.c`:** `cmd_next_entry` and `cmd_decode` stay within table bounds.
- **LESSBINFMT:** `%n` is filtered out.

**Not covered:** `tags.c` parsing in depth, the `cmdbuf.c` history-file write path (permissions, symlinks), restoring marks in `mark.c`, and the fork's new `line.c`/`input.c`/`search.c` code beyond the OSC paths.
