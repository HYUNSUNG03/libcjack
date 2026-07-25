"""Driving patchelf, and cleaning up after it.

patchelf is known to corrupt certain binaries, so patching always happens
behind a backup and is verified afterwards.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .errors import LibcjackError


def require_patchelf() -> None:
    if shutil.which("patchelf") is None:
        raise LibcjackError(
            "patchelf not found on PATH.\n"
            "  Debian/Ubuntu:  sudo apt install patchelf\n"
            "  Arch:           sudo pacman -S patchelf\n"
            "  Fedora:         sudo dnf install patchelf"
        )


def backup(binary: Path) -> Path:
    """Write `<name>.orig`, never overwriting an existing one.

    Overwriting on a second run would promote an already-patched binary to
    "the original" and there would be no way back.
    """
    original = binary.with_name(binary.name + ".orig")
    if not original.exists():
        shutil.copy2(binary, original)
    return original


def apply_patch(binary: Path, interpreter: Path, rpath: str) -> None:
    """Set the interpreter and rpath.

    The interpreter is an absolute path: PT_INTERP knows nothing about
    `$ORIGIN`, and a relative one breaks the moment you run from elsewhere.

    `--force-rpath` writes DT_RPATH instead of DT_RUNPATH. RUNPATH does not
    apply to transitive dependencies, so a library pulling in another library
    would escape it.
    """
    result = subprocess.run(
        [
            "patchelf",
            "--set-interpreter",
            str(interpreter),
            "--force-rpath",
            "--set-rpath",
            rpath,
            str(binary),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise LibcjackError(f"patchelf failed:\n{result.stderr.strip()}")


def read_back(binary: Path) -> tuple[str, str]:
    """Read the patched values back out of the binary to confirm them."""

    def query(flag: str) -> str:
        result = subprocess.run(
            ["patchelf", flag, str(binary)], capture_output=True, text=True
        )
        return result.stdout.strip() if result.returncode == 0 else "(unreadable)"

    return query("--print-interpreter"), query("--print-rpath")


def verify(binary: Path) -> tuple[bool, str]:
    """Check resolution with `ldd`. The challenge itself is never executed."""
    if shutil.which("ldd") is None:
        return True, "(ldd unavailable, skipping verification)"

    result = subprocess.run(
        ["ldd", str(binary)], capture_output=True, text=True, timeout=20
    )
    output = (result.stdout + result.stderr).strip()
    ok = result.returncode == 0 and "not found" not in output
    return ok, output
