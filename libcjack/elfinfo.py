"""바이너리에서 필요한 최소한의 ELF 정보만 읽는다.

libcjack이 알아야 하는 건 두 가지뿐이라 외부 파서를 쓰지 않는다:
아키텍처(이미지 안 어느 경로에서 libc를 찾을지)와 glibc 배너 문자열.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .errors import LibcjackError

ELF_MAGIC = b"\x7fELF"

# e_machine -> libcjack이 쓰는 아키텍처 이름
_MACHINES = {
    0x03: "i386",
    0x3E: "x86_64",
    0xB7: "aarch64",
}

# libc.so.6 안에 통째로 박혀 있는 배너.
# 예: "GNU C Library (Ubuntu GLIBC 2.27-3ubuntu1) stable release version 2.27."
_BANNER_RE = re.compile(rb"GNU C Library [^\x00\n]{0,200}")
_VERSION_RE = re.compile(r"release version (\d+\.\d+)")


@dataclass
class ElfInfo:
    arch: str
    bits: int


def read_elf_info(path: Path) -> ElfInfo:
    with path.open("rb") as f:
        header = f.read(20)

    if len(header) < 20 or header[:4] != ELF_MAGIC:
        raise LibcjackError(f"{path} 는 ELF 파일이 아닙니다.")

    ei_class = header[4]
    if ei_class not in (1, 2):
        raise LibcjackError(f"{path}: 알 수 없는 ELF class ({ei_class}).")

    endian = "little" if header[5] == 1 else "big"
    e_machine = int.from_bytes(header[18:20], endian)

    arch = _MACHINES.get(e_machine)
    if arch is None:
        raise LibcjackError(
            f"{path}: 지원하지 않는 아키텍처입니다 (e_machine=0x{e_machine:x}). "
            "현재 x86_64 / i386 / aarch64 만 지원합니다."
        )

    return ElfInfo(arch=arch, bits=32 if ei_class == 1 else 64)


def read_glibc_banner(path: Path) -> str | None:
    """추출한 libc에서 배포판 리비전이 담긴 배너를 꺼낸다.

    이 배너가 중요한 이유: `2.27`이라는 upstream 버전만으로는 부족하다.
    우분투는 미티게이션을 하위 버전으로 백포트하므로 `2.27-3ubuntu1`과
    `2.27-3ubuntu1.6`은 동작이 다르다. 그 차이는 배너에만 남는다.
    """
    match = _BANNER_RE.search(path.read_bytes())
    return match.group(0).decode("utf-8", "replace").strip() if match else None


def glibc_version(banner: str | None) -> str | None:
    """배너에서 upstream 버전(`2.27`)만 뽑는다. 추출 파일 이름에 쓴다."""
    if not banner:
        return None
    match = _VERSION_RE.search(banner)
    return match.group(1) if match else None
