"""Work out which base image a Dockerfile sits on.

Reading the `FROM` line without building is the default. Most CTF Dockerfiles
never touch libc -- they install socat and copy a binary in -- so the base
image's libc is already the right answer and a build is pure waste.
"""

from __future__ import annotations

import re
from pathlib import Path

from .errors import LibcjackError

_ARG_RE = re.compile(
    r"^\s*ARG\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>\S+)", re.IGNORECASE
)
_FROM_RE = re.compile(r"^\s*FROM\s+(?P<rest>.+)$", re.IGNORECASE)
_VAR_RE = re.compile(r"\$\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)\}|\$(?P<bare>[A-Za-z_][A-Za-z0-9_]*)")

# Commands that can replace libc itself. Without --build these mean the base
# image will hand back the wrong libc.
#
# `apt-get update` is deliberately absent: it only refreshes package lists.
# What actually moves libc is the upgrade family and installing libc6 outright.
_LIBC_RISK = [
    (re.compile(r"\bapt(-get)?\s+.*\bdist-upgrade\b"), "apt-get dist-upgrade"),
    (re.compile(r"\bapt(-get)?\s+.*\bupgrade\b"), "apt-get upgrade"),
    (re.compile(r"\blibc6\b"), "explicit libc6 install"),
    (re.compile(r"\bapk\s+upgrade\b"), "apk upgrade"),
    (re.compile(r"\b(yum|dnf)\s+.*\b(update|upgrade)\b"), "yum/dnf update"),
    (re.compile(r"\bglibc\b"), "explicit glibc install"),
]


def _logical_lines(text: str) -> list[str]:
    """Drop comments and join backslash continuations into single lines."""
    lines: list[str] = []
    buffer = ""
    for raw in text.splitlines():
        stripped = raw.strip()
        if not buffer and (not stripped or stripped.startswith("#")):
            continue
        if stripped.endswith("\\"):
            buffer += stripped[:-1] + " "
            continue
        lines.append(buffer + stripped)
        buffer = ""
    if buffer:
        lines.append(buffer)
    return lines


def _expand(text: str, args: dict[str, str]) -> str:
    def replace(match: re.Match) -> str:
        name = match.group("braced") or match.group("bare")
        return args.get(name, match.group(0))

    return _VAR_RE.sub(replace, text)


def parse_base_image(path: Path) -> str:
    """Return the image the Dockerfile ultimately runs on.

    In a multi-stage build the last `FROM` is the runtime stage. If that stage
    refers to an earlier one by name, walk back until a real image turns up.
    """
    if not path.is_file():
        raise LibcjackError(f"No Dockerfile at {path}")

    args: dict[str, str] = {}
    stages: dict[str, str] = {}
    last_image: str | None = None

    for line in _logical_lines(path.read_text(encoding="utf-8", errors="replace")):
        arg_match = _ARG_RE.match(line)
        if arg_match:
            args[arg_match.group("name")] = arg_match.group("value").strip("\"'")
            continue

        from_match = _FROM_RE.match(line)
        if not from_match:
            continue

        tokens = [t for t in _expand(from_match.group("rest"), args).split() if not t.startswith("--")]
        if not tokens:
            continue

        image = tokens[0]
        if len(tokens) >= 3 and tokens[1].lower() == "as":
            stages[tokens[2]] = image
        last_image = image

    if last_image is None:
        raise LibcjackError(f"No FROM line found in {path}")

    seen: set[str] = set()
    while last_image in stages and last_image not in seen:
        seen.add(last_image)
        last_image = stages[last_image]

    return last_image


def scan_libc_risk(path: Path) -> list[str]:
    """List the libc-moving commands this Dockerfile contains, if any."""
    found: list[str] = []
    for line in _logical_lines(path.read_text(encoding="utf-8", errors="replace")):
        if not re.match(r"^\s*RUN\b", line, re.IGNORECASE):
            continue
        for pattern, label in _LIBC_RISK:
            if pattern.search(line) and label not in found:
                found.append(label)
    return found
