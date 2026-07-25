"""ELF header reading and glibc banner extraction."""

import pytest

from libcjack.elfinfo import glibc_version, read_elf_info, read_glibc_banner
from libcjack.errors import LibcjackError


def make_elf(tmp_path, ei_class: int, e_machine: int):
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = ei_class
    header[5] = 1  # little endian
    header[18:20] = e_machine.to_bytes(2, "little")
    path = tmp_path / "binary"
    path.write_bytes(bytes(header))
    return path


def test_x86_64(tmp_path):
    info = read_elf_info(make_elf(tmp_path, 2, 0x3E))
    assert (info.arch, info.bits) == ("x86_64", 64)


def test_i386(tmp_path):
    info = read_elf_info(make_elf(tmp_path, 1, 0x03))
    assert (info.arch, info.bits) == ("i386", 32)


def test_aarch64(tmp_path):
    info = read_elf_info(make_elf(tmp_path, 2, 0xB7))
    assert info.arch == "aarch64"


def test_not_an_elf(tmp_path):
    path = tmp_path / "text"
    path.write_bytes(b"#!/bin/sh\necho hi\n")
    with pytest.raises(LibcjackError, match="not an ELF"):
        read_elf_info(path)


def test_too_short(tmp_path):
    path = tmp_path / "stub"
    path.write_bytes(b"\x7fELF")
    with pytest.raises(LibcjackError):
        read_elf_info(path)


def test_unsupported_arch(tmp_path):
    with pytest.raises(LibcjackError, match="unsupported architecture"):
        read_elf_info(make_elf(tmp_path, 2, 0xF3))  # riscv


def test_banner_carries_distro_revision(tmp_path):
    """Same upstream version, different revision, different libc."""
    banner = b"GNU C Library (Ubuntu GLIBC 2.27-3ubuntu1) stable release version 2.27."
    path = tmp_path / "libc.so.6"
    path.write_bytes(b"\x00" * 32 + banner + b"\x00" * 32)

    found = read_glibc_banner(path)
    assert found == banner.decode()
    assert "2.27-3ubuntu1" in found
    assert glibc_version(found) == "2.27"


def test_banner_absent(tmp_path):
    path = tmp_path / "libc.so.6"
    path.write_bytes(b"\x00" * 64)
    assert read_glibc_banner(path) is None
    assert glibc_version(None) is None
