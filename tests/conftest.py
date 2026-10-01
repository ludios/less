"""
Test files, generated deterministically into a temporary directory.
"""
import os
import random

import pytest

from lessdrive import LESS_BIN

PRINTABLE = bytes(range(0x20, 0x7f))
CONTROLS = bytes([0x00, 0x01, 0x07, 0x0b, 0x1a, 0x1b, 0x1f, 0x7f])
UTF8 = ["é".encode(), "ü".encode(), "中".encode(), "文".encode(), b"\xff", b"\xf8", b"\xc3", b"\xe4\xb8"]


def random_line(rng, length, extra=()):
    """
    Return a random line (without newline).
      rng:    random.Random to use.
      length: number of units.
      extra:  byte strings to mix in with printable ASCII, about 1 in 8 units.
    """
    out = []
    for _ in range(length):
        if extra and rng.random() < 0.125:
            out.append(rng.choice(extra))
        else:
            out.append(bytes([rng.choice(PRINTABLE)]))
    return b"".join(out)


def edge_lengths():
    """Line lengths that land exactly on, or next to, screen line boundaries."""
    lengths = []
    for width in (80, 72, 37, 29, 200, 192):
        for k in (1, 2, 3):
            lengths += [width * k - 1, width * k, width * k + 1]
    return lengths


def make_files(rng):
    """
    Build the test files.
      rng: random.Random to use.
    Returns {name: contents}.
    """
    files = {}
    files["ascii"] = b"\n".join(random_line(rng, n) for n in edge_lengths() + [rng.randrange(0, 250) for _ in range(150)]) + b"\n"
    files["controls"] = b"\n".join(random_line(rng, n, [bytes([c]) for c in CONTROLS]) for n in edge_lengths() + [rng.randrange(0, 250) for _ in range(100)]) + b"\n"
    files["tabs"] = b"\n".join(random_line(rng, n, [b"\t", b"\t\t"]) for n in edge_lengths() + [rng.randrange(0, 250) for _ in range(100)]) + b"\n"
    files["utf8"] = b"\n".join(random_line(rng, n, UTF8) for n in edge_lengths() + [rng.randrange(0, 250) for _ in range(100)]) + b"\n"
    files["crlf"] = b"".join(random_line(rng, n, [b"\r"]) + rng.choice([b"\r\n", b"\n"]) for n in edge_lengths() + [rng.randrange(0, 120) for _ in range(100)])
    files["empty_lines"] = b"\n" * 5 + b"x\n" + b"\n" * 40 + b"y\n\n"
    files["no_final_newline"] = b"\n".join(random_line(rng, rng.randrange(0, 150)) for _ in range(60))
    files["one_line_no_newline"] = b"just one line"
    # An incomplete UTF-8 character at EOF, where its <XX> form may not fit.
    files["incomplete_char_at_eof"] = b"".join(random_line(rng, n) + b"\n" for n in [10, 78, 79, 80] * 8) + b"x" * 79 + b"\xc3"
    files["long_lines"] = b"".join([
        b"short\n",
        random_line(rng, 300000) + b"\n",
        b"between\n",
        random_line(rng, 270000, [bytes([c]) for c in CONTROLS] + [b"\t"]) + b"\n",
        b"end",
    ])
    files["nul_line"] = b"head\n" + b"\0" * 100000 + b"\ntail\n"
    files["long_mixed"] = (random_line(rng, 20000, UTF8 + [b"\r", b"\r\r", b"\t"] + [bytes([c]) for c in CONTROLS]) + b"\n"
        + b"\xff" * 30 + random_line(rng, 3000) + b"\n")
    return files


@pytest.fixture(scope="session")
def files(tmp_path_factory):
    """Write the test files; returns {name: (path, contents)}."""
    assert os.access(LESS_BIN, os.X_OK), "build less first, or set LESS_BIN"
    d = tmp_path_factory.mktemp("files")
    out = {}
    for name, data in make_files(random.Random(1)).items():
        path = d / name
        path.write_bytes(data)
        out[name] = (str(path), data)
    return out
