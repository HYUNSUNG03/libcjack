"""libcjack 커맨드라인."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__, docker, dockerfile, elfinfo, patch
from .errors import LibcjackError

_COLOR = sys.stderr.isatty() and os.environ.get("NO_COLOR") is None


def _paint(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


def info(message: str) -> None:
    print(f"{_paint('[*]', '34')} {message}", file=sys.stderr)


def good(message: str) -> None:
    print(f"{_paint('[+]', '32')} {message}", file=sys.stderr)


def warn(message: str) -> None:
    print(f"{_paint('[!]', '33')} {message}", file=sys.stderr)


def detail(message: str) -> None:
    print(f"    {message}", file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="libcjack",
        description=(
            "도커 이미지에서 libc와 ld를 꺼내 챌린지 바이너리에 patchelf 합니다. "
            "컨테이너를 실행하지 않으므로 이미지 안의 libc가 손상되지 않습니다."
        ),
        epilog=(
            "예시:\n"
            "  libcjack ./chall                              현재 폴더의 Dockerfile 사용\n"
            "  libcjack ./chall --from ubuntu:18.04          이미지 직접 지정\n"
            "  libcjack ./chall -f ./Dockerfile --build      Dockerfile을 빌드해서 사용\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("binary", type=Path, help="patchelf 할 챌린지 바이너리")

    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--from",
        dest="image",
        metavar="IMAGE",
        help="libc를 꺼낼 도커 이미지 (태그 또는 digest)",
    )
    source.add_argument(
        "-f",
        "--from-dockerfile",
        dest="dockerfile",
        type=Path,
        metavar="PATH",
        help="Dockerfile 경로 (생략 시 바이너리 옆의 Dockerfile을 찾음)",
    )

    parser.add_argument(
        "--build",
        action="store_true",
        help="Dockerfile을 실제로 빌드해서 그 결과 이미지를 쓴다 "
        "(Dockerfile이 libc를 바꾸는 경우에만 필요)",
    )
    parser.add_argument(
        "--libs-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="추출한 라이브러리를 놓을 폴더 (기본: 바이너리 옆의 libs)",
    )
    parser.add_argument("-V", "--version", action="version", version=f"libcjack {__version__}")
    return parser


def resolve_image(args: argparse.Namespace, binary: Path) -> str:
    """어느 이미지에서 뽑을지 정한다."""
    if args.image:
        if args.build:
            warn("--from 과 함께 쓴 --build 는 무시됩니다.")
        return args.image

    path = args.dockerfile
    if path is None:
        candidate = binary.parent / "Dockerfile"
        if not candidate.is_file():
            raise LibcjackError(
                "Dockerfile을 찾지 못했습니다. --from 으로 이미지를 지정하거나 "
                "-f 로 Dockerfile 경로를 주세요."
            )
        path = candidate

    info(f"Dockerfile: {path}")

    if args.build:
        info("Dockerfile 빌드 중 (Dockerfile 원본만 실행합니다)")
        image = docker.build_image(path, path.parent)
        detail(f"image {image}")
        return image

    base = dockerfile.parse_base_image(path)
    detail(f"base image  {base}")

    risky = dockerfile.scan_libc_risk(path)
    if risky:
        warn(
            "이 Dockerfile은 libc를 바꿀 수 있는 명령을 담고 있습니다: "
            + ", ".join(risky)
        )
        detail("베이스 이미지의 libc는 원격과 다를 수 있습니다. --build 를 고려하세요.")

    return base


def extract(image: str, arch: str, libs_dir: Path) -> tuple[Path, Path, str | None]:
    """이미지에서 libc와 ld를 꺼내 libs_dir에 놓는다."""
    if not docker.image_exists_locally(image):
        info(f"이미지 받는 중: {image}")
        docker.pull_image(image)

    libs_dir.mkdir(parents=True, exist_ok=True)

    info("컨테이너 생성 (실행하지 않음)")
    with docker.stopped_container(image) as container_id:
        # DT_NEEDED가 `libc.so.6`을 요구하므로 파일 이름은 그대로여야 한다.
        libc_dest = libs_dir / "libc.so.6"
        found = docker.find_and_copy(container_id, docker.LIBC_PATHS[arch], libc_dest)
        if found is None:
            raise LibcjackError(
                f"이미지 {image} 에서 {arch} libc를 찾지 못했습니다.\n"
                "  시도한 경로: " + ", ".join(docker.LIBC_PATHS[arch]) + "\n"
                "  musl 기반 이미지(alpine 등)는 지원하지 않습니다."
            )
        libc_src, _ = found
        good(f"libc  {libc_src}")

        banner = elfinfo.read_glibc_banner(libc_dest)
        version = elfinfo.glibc_version(banner)

        ld_dest = libs_dir / (f"ld-{version}.so" if version else "ld.so")
        found = docker.find_and_copy(container_id, docker.LD_PATHS[arch], ld_dest)
        if found is None:
            raise LibcjackError(
                f"이미지 {image} 에서 {arch} 용 ld를 찾지 못했습니다.\n"
                "  시도한 경로: " + ", ".join(docker.LD_PATHS[arch])
            )
        ld_src, _ = found
        good(f"ld    {ld_src}")

    return libc_dest, ld_dest, banner


def run(args: argparse.Namespace) -> int:
    binary: Path = args.binary
    if not binary.is_file():
        raise LibcjackError(f"바이너리를 찾을 수 없습니다: {binary}")

    docker.require_docker()
    patch.require_patchelf()

    elf = elfinfo.read_elf_info(binary)
    info(f"대상: {binary}  ({elf.arch}, {elf.bits}-bit)")

    image = resolve_image(args, binary)
    libs_dir = (args.libs_dir or binary.parent / "libs").resolve()

    libc_path, ld_path, banner = extract(image, elf.arch, libs_dir)
    if banner:
        detail(banner)
    else:
        warn("glibc 배너를 읽지 못했습니다. glibc가 아닌 libc일 수 있습니다.")

    original = patch.backup(binary)
    info(f"백업: {original}")

    # rpath는 $ORIGIN 기준이라 폴더를 옮겨도 살아남는다. 인터프리터는
    # PT_INTERP가 $ORIGIN을 모르므로 절대 경로일 수밖에 없다.
    rpath = f"$ORIGIN/{os.path.relpath(libs_dir, binary.resolve().parent)}"
    patch.apply_patch(binary, ld_path, rpath)

    interpreter, actual_rpath = patch.read_back(binary)
    good("patchelf 완료")
    detail(f"interpreter  {interpreter}")
    detail(f"rpath        {actual_rpath}")

    ok, output = patch.verify(binary)
    info("검증 (ldd):")
    for line in output.splitlines():
        detail(line.strip())

    if not ok:
        warn("해석되지 않는 라이브러리가 있습니다. 위 출력을 확인하세요.")
        detail(f"되돌리기: cp {original} {binary}")
        return 1

    good(f"완료.  되돌리려면: cp {original} {binary}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except LibcjackError as error:
        print(f"{_paint('[x]', '31')} {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
