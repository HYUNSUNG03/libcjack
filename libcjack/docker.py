"""도커 이미지에서 파일을 꺼낸다 — 컨테이너를 실행하지 않고.

libcjack의 존재 이유가 이 파일에 있다. `docker create`는 컨테이너를 만들기만
하고 실행하지 않으므로, 안에서 `apt`가 한 줄도 돌지 않는다. 그래서 이미지가
갖고 있던 libc가 손상 없이 그대로 나온다.

이 불변식을 깨지 말 것: 여기서 `docker run`이나 `docker start`를 부르면 안 된다.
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

# 아키텍처별로 libc가 있을 법한 경로. 배포판마다 다르므로 순서대로 시도한다.
# 컨테이너를 실행하지 않고는 `ls`를 할 수 없으니, `docker cp`의 성공 여부 자체를
# 존재 확인으로 쓴다.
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
        raise LibcjackError(
            "docker 명령을 찾을 수 없습니다. 도커를 설치한 뒤 다시 시도하세요."
        )

    probe = subprocess.run(["docker", "info"], capture_output=True, text=True)
    if probe.returncode != 0:
        raise LibcjackError(
            "도커 데몬에 연결할 수 없습니다. 데몬이 떠 있는지, 권한이 있는지 확인하세요.\n"
            f"  {probe.stderr.strip().splitlines()[-1] if probe.stderr.strip() else ''}"
        )


def image_exists_locally(image: str) -> bool:
    probe = subprocess.run(
        ["docker", "image", "inspect", image], capture_output=True, text=True
    )
    return probe.returncode == 0


def pull_image(image: str) -> None:
    result = subprocess.run(["docker", "pull", image], capture_output=True, text=True)
    if result.returncode != 0:
        raise LibcjackError(f"이미지를 받지 못했습니다: {image}\n  {result.stderr.strip()}")


def build_image(dockerfile: Path, context: Path) -> str:
    """Dockerfile을 빌드하고 이미지 ID를 돌려준다.

    Dockerfile 원본만 실행한다. libcjack은 어떤 명령도 주입하지 않는다 —
    주입하는 순간 이 도구가 막으려던 바로 그 오염이 된다.
    """
    result = subprocess.run(
        ["docker", "build", "-q", "-f", str(dockerfile), str(context)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise LibcjackError(f"docker build 실패:\n{result.stderr.strip()}")

    lines = [line for line in result.stdout.strip().splitlines() if line.strip()]
    if not lines:
        raise LibcjackError("docker build가 이미지 ID를 출력하지 않았습니다.")
    return lines[-1]


@contextmanager
def stopped_container(image: str) -> Iterator[str]:
    """이미지로 컨테이너를 만들되 실행하지 않는다. 나갈 때 반드시 지운다.

    `docker create`는 명령어를 검증하지 않으므로 `/bin/sh`가 없는 이미지여도
    문제없다. 어차피 실행하지 않는다.
    """
    result = subprocess.run(
        ["docker", "create", image, "/bin/sh"], capture_output=True, text=True
    )
    if result.returncode != 0:
        raise LibcjackError(f"컨테이너를 만들지 못했습니다:\n{result.stderr.strip()}")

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
    """컨테이너의 `src`를 호스트의 `dest`로 복사한다. 없으면 False.

    이미지 안의 `libc.so.6`는 보통 `libc-2.27.so`로 가는 심볼릭 링크다.
    `docker cp -L`이 대개 따라가지만, 따라가지 못한 경우 직접 링크를 풀어
    실체를 가져온다. 안 그러면 깨진 링크만 남는다.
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
    """후보 경로를 순서대로 시도해 첫 성공을 돌려준다."""
    for candidate in candidates:
        if copy_out(container_id, candidate, dest):
            dest.chmod(0o755)
            return candidate, dest
    return None
