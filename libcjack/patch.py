"""patchelf 호출과 그 뒤처리.

patchelf가 바이너리를 깨뜨리는 알려진 케이스가 있으므로, 패치는 항상
백업 뒤에 하고 끝나면 검증한다.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .errors import LibcjackError


def require_patchelf() -> None:
    if shutil.which("patchelf") is None:
        raise LibcjackError(
            "patchelf 명령을 찾을 수 없습니다.\n"
            "  Debian/Ubuntu:  sudo apt install patchelf\n"
            "  Arch:           sudo pacman -S patchelf\n"
            "  Fedora:         sudo dnf install patchelf"
        )


def backup(binary: Path) -> Path:
    """`<name>.orig`를 만든다. 이미 있으면 덮어쓰지 않는다.

    두 번째 실행에서 덮어쓰면 이미 패치된 바이너리가 '원본'이 되어버려
    되돌릴 방법이 사라진다.
    """
    original = binary.with_name(binary.name + ".orig")
    if not original.exists():
        shutil.copy2(binary, original)
    return original


def apply_patch(binary: Path, interpreter: Path, rpath: str) -> None:
    """인터프리터와 rpath를 박는다.

    인터프리터는 절대 경로다. PT_INTERP는 `$ORIGIN`을 모르고, 상대 경로면
    실행 위치에 따라 깨진다.

    rpath는 `--force-rpath`로 DT_RUNPATH 대신 DT_RPATH를 쓴다. RUNPATH는
    전이 의존성에 적용되지 않아서, 라이브러리가 라이브러리를 당길 때 뚫린다.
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
        raise LibcjackError(f"patchelf 실패:\n{result.stderr.strip()}")


def read_back(binary: Path) -> tuple[str, str]:
    """패치된 값을 바이너리에서 다시 읽어 확인한다."""

    def query(flag: str) -> str:
        result = subprocess.run(
            ["patchelf", flag, str(binary)], capture_output=True, text=True
        )
        return result.stdout.strip() if result.returncode == 0 else "(읽기 실패)"

    return query("--print-interpreter"), query("--print-rpath")


def verify(binary: Path) -> tuple[bool, str]:
    """`ldd`로 실제 해석되는지 본다. 실행 파일 자체를 돌리지는 않는다."""
    if shutil.which("ldd") is None:
        return True, "(ldd가 없어 검증을 건너뜁니다)"

    result = subprocess.run(
        ["ldd", str(binary)], capture_output=True, text=True, timeout=20
    )
    output = (result.stdout + result.stderr).strip()
    ok = result.returncode == 0 and "not found" not in output
    return ok, output
