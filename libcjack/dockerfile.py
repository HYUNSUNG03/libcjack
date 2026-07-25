"""Dockerfile에서 베이스 이미지를 알아낸다.

빌드하지 않고 `FROM` 줄만 읽는 게 기본 동작이다. 대부분의 CTF Dockerfile은
libc를 건드리지 않으므로(socat 정도만 깐다) 베이스 이미지의 libc가 곧 정답이고,
빌드는 순수한 낭비다.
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

# libc 자체를 바꿀 수 있는 명령들. 이게 보이면 `--build` 없이는 틀린 libc를 준다.
# `apt-get update`는 패키지 목록만 갱신하므로 여기 없다 — 실제로 올리는 건
# upgrade 계열과 libc6 명시적 설치다.
_LIBC_RISK = [
    (re.compile(r"\bapt(-get)?\s+.*\bdist-upgrade\b"), "apt-get dist-upgrade"),
    (re.compile(r"\bapt(-get)?\s+.*\bupgrade\b"), "apt-get upgrade"),
    (re.compile(r"\blibc6\b"), "libc6 직접 설치"),
    (re.compile(r"\bapk\s+upgrade\b"), "apk upgrade"),
    (re.compile(r"\b(yum|dnf)\s+.*\b(update|upgrade)\b"), "yum/dnf update"),
    (re.compile(r"\bglibc\b"), "glibc 직접 설치"),
]


def _logical_lines(text: str) -> list[str]:
    """주석을 버리고 백슬래시 줄바꿈을 이어붙여 논리적인 한 줄로 만든다."""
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
    """Dockerfile이 최종적으로 깔고 앉는 베이스 이미지를 돌려준다.

    멀티스테이지면 마지막 `FROM`이 실행 이미지다. 그 FROM이 앞 스테이지를
    이름으로 참조하면 실제 이미지가 나올 때까지 거슬러 올라간다.
    """
    if not path.is_file():
        raise LibcjackError(f"Dockerfile을 찾을 수 없습니다: {path}")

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
        raise LibcjackError(f"{path} 에서 FROM 줄을 찾지 못했습니다.")

    seen: set[str] = set()
    while last_image in stages and last_image not in seen:
        seen.add(last_image)
        last_image = stages[last_image]

    return last_image


def scan_libc_risk(path: Path) -> list[str]:
    """libc를 바꿀 수 있는 명령을 찾아 이름 목록으로 돌려준다."""
    found: list[str] = []
    for line in _logical_lines(path.read_text(encoding="utf-8", errors="replace")):
        if not re.match(r"^\s*RUN\b", line, re.IGNORECASE):
            continue
        for pattern, label in _LIBC_RISK:
            if pattern.search(line) and label not in found:
                found.append(label)
    return found
