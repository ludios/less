"""
Run less in a pseudo-terminal, send it keys, and look at its screen
(as rendered by the pyte terminal emulator), its prompt, and its
resource use.
"""
import atexit
import fcntl
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import time

import pyte

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LESS_BIN = os.environ.get("LESS_BIN") or os.path.join(REPO, "less")

# An empty HOME of our own, so that no lesskey file (the user's, or in a
# shared /tmp, another user's) changes what less does.
HOME = tempfile.mkdtemp(prefix="lessdrive-home-")
atexit.register(shutil.rmtree, HOME, True)

# A prompt that reports the byte offset of the top screen line,
# the line number of the top line, and whether we're at EOF.
PROMPT = "-Ps[%bt %lt ?e1:0.]"
PROMPT_RE = re.compile(r"^\[(\d+|\?) (\d*|\?) ([01])\]")

# Memory (KiB) less should stay within, even for huge inputs,
# unless it's keeping a pipe's or a device's data.
MAX_RSS_KB = 64 * 1024


def has_pcre2():
    """Return whether less was built with PCRE2."""
    return b"PCRE2" in subprocess.run([LESS_BIN, "--version"], capture_output=True).stdout


class Less:
    """A less process running in a pseudo-terminal."""

    def __init__(self, args, rows=24, cols=80, stdin_cmd=None, env=None, startup_timeout=60):
        """
        Start less, and wait for it to finish starting up.
          args:            arguments for less (options and file names).
          rows/cols:       size of the terminal.
          stdin_cmd:       if given, a shell command whose output is piped into less.
          env:             extra environment variables, e.g. {"LESS": "-IMx4R"}.
          startup_timeout: seconds to wait for less to become idle.
        """
        self.rows = rows
        self.cols = cols
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        full_env = {
            "TERM": "xterm",
            "LANG": "C.UTF-8",
            "LESSHISTFILE": "-",
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": HOME,
            "LESS": "-+R",  # model.py doesn't know -R, the default since less 712.
        }
        for name in ("ASAN_OPTIONS", "UBSAN_OPTIONS"):
            if name in os.environ:
                full_env[name] = os.environ[name]  # For testing a sanitizer build.
        full_env.update(env or {})
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                if stdin_cmd is not None:
                    cmd = stdin_cmd + " | exec " + " ".join([_shquote(LESS_BIN)] + [_shquote(a) for a in args])
                    os.execve("/bin/sh", ["sh", "-c", cmd], full_env)
                os.execve(LESS_BIN, [LESS_BIN] + list(args), full_env)
            finally:
                os._exit(127)  # Don't go on running the tests in the child.
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.less_pid = self.pid if stdin_cmd is None else None
        self.wait_idle(timeout=startup_timeout)

    def _pid(self):
        """Return the pid of the less process (not of the shell feeding it)."""
        deadline = time.time() + 5
        while self.less_pid is None and time.time() < deadline:
            try:
                with open(f"/proc/{self.pid}/task/{self.pid}/children") as f:
                    kids = [int(k) for k in f.read().split()]
            except FileNotFoundError:
                kids = []
            for k in kids:
                try:
                    if os.path.realpath(f"/proc/{k}/exe") == os.path.realpath(LESS_BIN):
                        self.less_pid = k
                except FileNotFoundError:
                    pass
            if self.less_pid is None:
                time.sleep(0.02)
        return self.less_pid

    def _pump(self, timeout):
        """
        Feed any output from less to the terminal emulator.
          timeout: seconds to wait for output.
        Returns whether there was any output.
        """
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return False
        try:
            data = os.read(self.fd, 1 << 16)
        except OSError:
            return False
        self.stream.feed(data)
        return bool(data)

    def _stat(self):
        """
        Return (state, CPU time used in clock ticks) of the less process,
        or None if it has exited.  The state is a letter from /proc/PID/stat:
        S if it's waiting for something, R if it's running or waiting for a CPU.
        """
        try:
            with open(f"/proc/{self._pid()}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
        except (FileNotFoundError, TypeError):
            return None
        if fields[0] == "Z":
            return None
        return fields[0], int(fields[11]) + int(fields[12])

    def cpu_ticks(self):
        """Return the CPU time (in clock ticks) less has used, or None if it has exited."""
        stat = self._stat()
        return None if stat is None else stat[1]

    def wait_idle(self, quiet=0.1, timeout=60):
        """
        Wait until less has stopped producing output, using CPU, and
        waiting for its turn on a busy machine's CPUs.
          quiet:   how long (seconds) it must be quiet.
          timeout: give up after this long (seconds).
        Returns whether less became idle (False if it's still busy, or exited).
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            stat = self._stat()
            if stat is None:
                return False
            if not self._pump(quiet) and stat[0] == "S" and self._stat() == stat:
                return True
        return False

    def keys(self, s, timeout=60):
        """
        Send keystrokes and wait for less to finish handling them.
          s:       the keys (str).
          timeout: seconds to wait for less to become idle.
        Returns whether less became idle.
        """
        os.write(self.fd, s.encode())
        return self.wait_idle(timeout=timeout)

    def interrupt(self):
        """Press ^C without waiting."""
        os.write(self.fd, b"\x03")

    def wait_for_text(self, text, timeout=10):
        """
        Wait until some text appears on the screen.
          text:    the text.
          timeout: seconds to wait.
        Returns whether it appeared.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(text in line for line in self.lines()):
                return True
            self._pump(0.05)
        return False

    def lines(self):
        """Return the screen as a list of strings, each exactly cols wide."""
        return list(self.screen.display)

    def reversed_cells(self, row):
        """
        Return which cells of a screen row are in reverse video
        (how less highlights search matches by default).
          row: screen row index.
        """
        line = self.screen.buffer[row]
        return [line[x].reverse for x in range(self.cols)]

    def prompt(self):
        """
        Parse the prompt set by PROMPT.
        Returns (top byte offset, top line number, at EOF), with None for an
        offset or line number less doesn't know; or None if the bottom line
        isn't such a prompt (e.g. it shows a message).
        """
        m = PROMPT_RE.match(self.lines()[-1])
        if m is None:
            return None
        top, linenum = m.group(1), m.group(2)
        return (int(top) if top.isdigit() else None, int(linenum) if linenum.isdigit() else None, m.group(3) == "1")

    def dismiss_messages(self, limit=4):
        """
        Press RETURN while the bottom line shows a message waiting for it.
          limit: the most messages to dismiss (some commands give a few in a row).
        Returns whether the messages are gone.
        """
        for _ in range(limit):
            if not self.lines()[-1].rstrip().endswith("(press RETURN)"):
                return True
            if not self.keys("\r"):
                return False
        return not self.lines()[-1].rstrip().endswith("(press RETURN)")

    def peak_rss_kb(self):
        """Return the peak resident set size of less, in KiB."""
        with open(f"/proc/{self._pid()}/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1])
        return None

    def quit(self, timeout=5):
        """
        Press q and wait for less to exit.
          timeout: seconds to wait.
        Returns whether less exited.
        """
        os.write(self.fd, b"q")
        deadline = time.time() + timeout
        while time.time() < deadline:
            self._pump(0.05)
            if os.waitpid(self.pid, os.WNOHANG)[0] != 0:
                self.pid = None
                self.less_pid = None  # Reaped (by us, or by the shell); don't kill its pid later.
                return True
        return False

    def close(self):
        """Kill less (if it's still running) and release the terminal."""
        for pid in {self.pid, self.less_pid}:
            if pid:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if self.pid:
            os.waitpid(self.pid, 0)
            self.pid = None
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _shquote(s):
    """Quote a string for /bin/sh."""
    return "'" + s.replace("'", "'\\''") + "'"
