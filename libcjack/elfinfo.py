"""Read the little bit of ELF that libcjack actually needs.

Only two facts matter here, which is why there is no ELF parser dependency:
the architecture (to know where to look for libc inside the image) and the
glibc banner string.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .errors import LibcjackError

ELF_MAGIC = b"\x7fELF"

# e_machine -> the architecture name libcjack uses internally
_MACHINES = {
    0x03: "i386",
    0x3E: "x86_64",
    0xB7: "aarch64",
}

# Baked verbatim into libc.so.6, e.g.
# "GNU C Library (Ubuntu GLIBC 2.27-3ubuntu1) stable release version 2.27."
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
        raise LibcjackError(f"{path} is not an ELF file.")

    ei_class = header[4]
    if ei_class not in (1, 2):
        raise LibcjackError(f"{path}: unknown ELF class ({ei_class}).")

    endian = "little" if header[5] == 1 else "big"
    e_machine = int.from_bytes(header[18:20], endian)

    arch = _MACHINES.get(e_machine)
    if arch is None:
        raise LibcjackError(
            f"{path}: unsupported architecture (e_machine=0x{e_machine:x}). "
            "libcjack currently handles x86_64, i386 and aarch64."
        )

    return ElfInfo(arch=arch, bits=32 if ei_class == 1 else 64)


def read_glibc_banner(path: Path) -> str | None:
    """Pull the banner carrying the distro package revision out of a libc.

    Why this matters: the upstream version alone (`2.27`) is not enough.
    Ubuntu backports mitigations into old glibc, so `2.27-3ubuntu1` and
    `2.27-3ubuntu1.6` behave differently. The banner is where that shows up.
    """
    match = _BANNER_RE.search(path.read_bytes())
    return match.group(0).decode("utf-8", "replace").strip() if match else None


def glibc_version(banner: str | None) -> str | None:
    """Extract just the upstream version (`2.27`), used to name the ld file."""
    if not banner:
        return None
    match = _VERSION_RE.search(banner)
    return match.group(1) if match else None
