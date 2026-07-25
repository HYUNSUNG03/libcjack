# libcjack

Pull `libc` and `ld` out of a Docker image and `patchelf` your pwn challenge binary — **without ever running the container**.

```
$ libcjack ./chall
[*] 대상: ./chall  (x86_64, 64-bit)
[*] Dockerfile: Dockerfile
    base image  ubuntu:18.04
[*] 이미지 받는 중: ubuntu:18.04
[*] 컨테이너 생성 (실행하지 않음)
[+] libc  /lib/x86_64-linux-gnu/libc.so.6
[+] ld    /lib/x86_64-linux-gnu/ld-linux-x86-64.so.2
    GNU C Library (Ubuntu GLIBC 2.27-3ubuntu1) stable release version 2.27.
[*] 백업: ./chall.orig
[+] patchelf 완료
    interpreter  /home/you/chall/libs/ld-2.27.so
    rpath        $ORIGIN/libs
[*] 검증 (ldd):
    linux-vdso.so.1 (0x00007ffd...)
    libc.so.6 => /home/you/chall/libs/libc.so.6 (0x00007f...)
[+] 완료.  되돌리려면: cp ./chall.orig ./chall
```

Now debug on your own machine, with your own gdb / pwndbg / pwntools, against the exact libc the remote runs.

## Why

You get a pwn challenge with a Dockerfile. To debug it you go inside the container and run:

```
apt-get update && apt-get install -y gdb python3
```

And your libc silently changes underneath you.

Not the major version — that still says `2.27`. But Ubuntu backports security fixes into old glibc, so `2.27-3ubuntu1` and `2.27-3ubuntu1.6` are **different libcs with the same version string**. The tcache double-free check (`e->key == tcache`) landed upstream in glibc 2.29, and Ubuntu backported it into 2.27. So your "2.27" heap exploit stops working, and nothing in the version number tells you why.

libcjack removes the problem instead of diagnosing it:

> **Never install anything in the container. The container is a libc supplier, nothing else.**

`docker create` builds a container without starting it, so `apt` never executes. The libc comes out exactly as the image had it.

## Install

```
pipx install git+https://github.com/HYUNSUNG03/libcjack
```

Requires `docker` and `patchelf` on your `PATH`:

```
sudo apt install patchelf
```

Linux x86_64 host, or WSL2.

## Usage

```
libcjack ./chall                            # use ./Dockerfile next to the binary
libcjack ./chall --from ubuntu:18.04        # name an image directly
libcjack ./chall --from ubuntu:bionic-20180426   # pin a dated tag
libcjack ./chall -f ./docker/Dockerfile     # point at a Dockerfile
libcjack ./chall -f ./Dockerfile --build    # build it first (see below)
```

| Flag | Meaning |
|---|---|
| `--from IMAGE` | Image tag or digest to extract from |
| `-f, --from-dockerfile PATH` | Dockerfile to read `FROM` out of |
| `--build` | Actually build the Dockerfile instead of reading its base image |
| `--libs-dir DIR` | Where to put the extracted libraries (default: `libs/` next to the binary) |

### When do you need `--build`?

Almost never. A typical CTF Dockerfile looks like this:

```dockerfile
FROM ubuntu:18.04
RUN apt-get update && apt-get install -y socat
COPY ./chall /chall
CMD socat tcp-l:1337,fork,reuseaddr exec:/chall
```

Nothing here touches libc, so the base image's libc *is* the remote's libc. libcjack reads the `FROM` line, pulls `ubuntu:18.04`, and skips the build entirely.

You need `--build` only when the Dockerfile changes libc itself — `apt-get upgrade`, `dist-upgrade`, or installing `libc6` explicitly. libcjack scans for those and warns you.

Even with `--build`, libcjack runs **only what the Dockerfile says**. It never injects a command of its own — doing that would recreate the exact contamination this tool exists to prevent.

### Pinning an older libc

`ubuntu:18.04` today is a rebuild with every security update applied — including the backported tcache check. If you want the original 2.27, use a dated tag:

```
libcjack ./chall --from ubuntu:bionic-20180426
```

## How it works

1. Read the binary's ELF header to get its architecture.
2. Resolve which image to use (`--from`, or the `FROM` line of a Dockerfile).
3. `docker create` — makes a container, **does not start it**.
4. `docker cp -L` the libc and ld out, following symlinks (`libc.so.6` is usually a link to `libc-2.27.so`).
5. `docker rm` the container.
6. Back up the binary to `<name>.orig`.
7. `patchelf --set-interpreter <libs>/ld-2.27.so --force-rpath --set-rpath '$ORIGIN/libs'`
8. Verify with `ldd`.

The rpath is `$ORIGIN`-relative so you can move the folder. The interpreter has to be absolute — `PT_INTERP` does not understand `$ORIGIN`. If you move the directory, re-run libcjack.

## Scope

libcjack does one thing. It does not unstrip symbols, fetch debug sources, generate a `solve.py`, or audit which mitigations your libc has. If you already have a `libc.so.6` file in hand, [pwninit](https://github.com/io12/pwninit) is the better tool and does much more — libcjack exists for the case where all you have is a Dockerfile.

glibc only. musl-based images (Alpine) are not supported.

## License

MIT
