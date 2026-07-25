"""Get files out of a Docker image without running the container.

This file is why libcjack exists. `docker create` builds a container but never
starts it, so not a single line of `apt` executes and the libc the image was
built with comes out untouched.

Do not break that invariant: nothing here may call `docker run` or `docker start`.
"""

from __future__ import annotations

import os
import posixpath
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .errors import LibcjackError

# Where libc might live, per architecture. Distros disagree, so these are tried
# in order. Since the container is never started we cannot `ls` inside it --
# whether `docker cp` succeeds is itself the existence check.
LIBC_PATHS = {
    "x86_64": [
        "/lib/x86_64-linux-gnu/libc.so.6",
        "/usr/lib/x86_64-linux-gnu/libc.so.6",
        "/lib64/libc.so.6",
        "/usr/lib64/libc.so.6",
        "/lib/libc.so.6",
    ],
    "i386": [
        "/lib/i386-linux-gnu/libc.so.6",
        "/usr/lib/i386-linux-gnu/libc.so.6",
        "/lib/libc.so.6",
        "/usr/lib/libc.so.6",
    ],
    "aarch64": [
        "/lib/aarch64-linux-gnu/libc.so.6",
        "/usr/lib/aarch64-linux-gnu/libc.so.6",
        "/lib64/libc.so.6",
    ],
}

LD_PATHS = {
    "x86_64": [
        "/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
        "/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
        "/lib64/ld-linux-x86-64.so.2",
        "/usr/lib64/ld-linux-x86-64.so.2",
    ],
    "i386": [
        "/lib/i386-linux-gnu/ld-linux.so.2",
        "/usr/lib/i386-linux-gnu/ld-linux.so.2",
        "/lib/ld-linux.so.2",
    ],
    "aarch64": [
        "/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1",
        "/lib/ld-linux-aarch64.so.1",
    ],
}


def require_docker() -> None:
    if shutil.which("docker") is None:
        raise LibcjackError("docker not found on PATH. Install Docker and try again.")

    probe = subprocess.run(["docker", "info"], capture_output=True, text=True)
    if probe.returncode != 0:
        tail = probe.stderr.strip().splitlines()
        raise LibcjackError(
            "Cannot reach the Docker daemon. Check that it is running and that "
            "you have permission to talk to it.\n"
            f"  {tail[-1] if tail else ''}"
        )


def image_exists_locally(image: str) -> bool:
    probe = subprocess.run(
        ["docker", "image", "inspect", image], capture_output=True, text=True
    )
    return probe.returncode == 0


def pull_image(image: str) -> None:
    result = subprocess.run(["docker", "pull", image], capture_output=True, text=True)
    if result.returncode != 0:
        raise LibcjackError(f"Could not pull {image}\n  {result.stderr.strip()}")


def build_image(dockerfile: Path, context: Path) -> str:
    """Build the Dockerfile and return the resulting image ID.

    Only what the Dockerfile says gets run. libcjack never injects a command of
    its own -- doing so would recreate the very contamination it exists to stop.
    """
    result = subprocess.run(
        ["docker", "build", "-q", "-f", str(dockerfile), str(context)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise LibcjackError(f"docker build failed:\n{result.stderr.strip()}")

    lines = [line for line in result.stdout.strip().splitlines() if line.strip()]
    if not lines:
        raise LibcjackError("docker build produced no image ID.")
    return lines[-1]


@contextmanager
def stopped_container(image: str) -> Iterator[str]:
    """Create a container from the image without starting it, then remove it.

    `docker create` does not validate the command, so naming `/bin/sh` is safe
    even for images that lack it. It is never going to run.
    """
    result = subprocess.run(
        ["docker", "create", image, "/bin/sh"], capture_output=True, text=True
    )
    if result.returncode != 0:
        raise LibcjackError(f"Could not create a container:\n{result.stderr.strip()}")

    container_id = result.stdout.strip()
    try:
        yield container_id
    finally:
        subprocess.run(
            ["docker", "rm", "-f", container_id], capture_output=True, text=True
        )


def _raw_copy(container_id: str, src: str, dest: Path) -> bool:
    result = subprocess.run(
        ["docker", "cp", "-L", f"{container_id}:{src}", str(dest)],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and dest.exists()


def copy_out(container_id: str, src: str, dest: Path) -> bool:
    """Copy `src` out of the container to `dest`. False if it is not there.

    Inside the image `libc.so.6` is usually a symlink to `libc-2.27.so`.
    `docker cp -L` follows it in most versions; where it does not, resolve the
    link by hand so we end up with the real file instead of a dangling one.
    """
    if not _raw_copy(container_id, src, dest):
        return False

    for _ in range(8):
        if not dest.is_symlink():
            return True

        target = os.readlink(dest)
        if not target.startswith("/"):
            target = posixpath.normpath(posixpath.join(posixpath.dirname(src), target))

        dest.unlink()
        if not _raw_copy(container_id, target, dest):
            return False
        src = target

    return False


def find_and_copy(
    container_id: str, candidates: list[str], dest: Path
) -> tuple[str, Path] | None:
    """Try each candidate path in order and return the first that works."""
    for candidate in candidates:
        if copy_out(container_id, candidate, dest):
            dest.chmod(0o755)
            return candidate, dest
    return None
