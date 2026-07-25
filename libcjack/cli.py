"""libcjack command line."""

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
            "Pull libc and ld out of a Docker image and patchelf your binary. "
            "The container is never started, so the image's libc stays intact."
        ),
        epilog=(
            "examples:\n"
            "  libcjack ./chall                            use the Dockerfile next to it\n"
            "  libcjack ./chall --from ubuntu:18.04        name an image directly\n"
            "  libcjack ./chall -f ./Dockerfile --build    build the Dockerfile first\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("binary", type=Path, help="the challenge binary to patch")

    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--from",
        dest="image",
        metavar="IMAGE",
        help="Docker image to extract from (tag or digest)",
    )
    source.add_argument(
        "-f",
        "--from-dockerfile",
        dest="dockerfile",
        type=Path,
        metavar="PATH",
        help="Dockerfile to read FROM out of (default: next to the binary)",
    )

    parser.add_argument(
        "--build",
        action="store_true",
        help="build the Dockerfile instead of reading its base image "
        "(only needed when the Dockerfile changes libc)",
    )
    parser.add_argument(
        "--libs-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="where to put the extracted libraries (default: libs/ next to the binary)",
    )
    parser.add_argument("-V", "--version", action="version", version=f"libcjack {__version__}")
    return parser


def resolve_image(args: argparse.Namespace, binary: Path) -> str:
    """Decide which image to extract from."""
    if args.image:
        if args.build:
            warn("--build is ignored when --from is given.")
        return args.image

    path = args.dockerfile
    if path is None:
        candidate = binary.parent / "Dockerfile"
        if not candidate.is_file():
            raise LibcjackError(
                "No Dockerfile found. Pass --from to name an image, or -f to "
                "point at a Dockerfile."
            )
        path = candidate

    info(f"Dockerfile: {path}")

    if args.build:
        info("building the Dockerfile (running only what it says)")
        image = docker.build_image(path, path.parent)
        detail(f"image {image}")
        return image

    base = dockerfile.parse_base_image(path)
    detail(f"base image  {base}")

    risky = dockerfile.scan_libc_risk(path)
    if risky:
        warn("this Dockerfile contains commands that can move libc: " + ", ".join(risky))
        detail("the base image's libc may differ from the remote. Consider --build.")

    return base


def extract(image: str, arch: str, libs_dir: Path) -> tuple[Path, Path, str | None]:
    """Pull libc and ld out of the image into libs_dir."""
    if not docker.image_exists_locally(image):
        info(f"pulling {image}")
        docker.pull_image(image)

    libs_dir.mkdir(parents=True, exist_ok=True)

    info("creating container (not started)")
    with docker.stopped_container(image) as container_id:
        # DT_NEEDED asks for `libc.so.6`, so the filename has to stay as is.
        libc_dest = libs_dir / "libc.so.6"
        found = docker.find_and_copy(container_id, docker.LIBC_PATHS[arch], libc_dest)
        if found is None:
            raise LibcjackError(
                f"No {arch} libc found in {image}.\n"
                "  tried: " + ", ".join(docker.LIBC_PATHS[arch]) + "\n"
                "  musl-based images (Alpine) are not supported."
            )
        libc_src, _ = found
        good(f"libc  {libc_src}")

        banner = elfinfo.read_glibc_banner(libc_dest)
        version = elfinfo.glibc_version(banner)

        ld_dest = libs_dir / (f"ld-{version}.so" if version else "ld.so")
        found = docker.find_and_copy(container_id, docker.LD_PATHS[arch], ld_dest)
        if found is None:
            raise LibcjackError(
                f"No {arch} ld found in {image}.\n"
                "  tried: " + ", ".join(docker.LD_PATHS[arch])
            )
        ld_src, _ = found
        good(f"ld    {ld_src}")

    return libc_dest, ld_dest, banner


def run(args: argparse.Namespace) -> int:
    binary: Path = args.binary
    if not binary.is_file():
        raise LibcjackError(f"No such binary: {binary}")

    docker.require_docker()
    patch.require_patchelf()

    elf = elfinfo.read_elf_info(binary)
    info(f"target: {binary}  ({elf.arch}, {elf.bits}-bit)")

    image = resolve_image(args, binary)
    libs_dir = (args.libs_dir or binary.parent / "libs").resolve()

    libc_path, ld_path, banner = extract(image, elf.arch, libs_dir)
    if banner:
        detail(banner)
    else:
        warn("no glibc banner found -- this may not be glibc.")

    original = patch.backup(binary)
    info(f"backup: {original}")

    # The rpath is $ORIGIN-relative so the folder can move. The interpreter
    # cannot be: PT_INTERP does not understand $ORIGIN.
    rpath = f"$ORIGIN/{os.path.relpath(libs_dir, binary.resolve().parent)}"
    patch.apply_patch(binary, ld_path, rpath)

    interpreter, actual_rpath = patch.read_back(binary)
    good("patched")
    detail(f"interpreter  {interpreter}")
    detail(f"rpath        {actual_rpath}")

    ok, output = patch.verify(binary)
    info("verifying with ldd:")
    for line in output.splitlines():
        detail(line.strip())

    if not ok:
        warn("some libraries did not resolve -- check the output above.")
        detail(f"to revert: cp {original} {binary}")
        return 1

    good(f"done.  to revert: cp {original} {binary}")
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
