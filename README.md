<div align="center">

# libcjack

**Pull `libc` and `ld` straight out of a Docker image and `patchelf` your pwn binary.**

*The container is never started. Not once.*

[![License](https://img.shields.io/badge/license-MIT-1f2328?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9+-1f2328?style=flat-square)](pyproject.toml)
[![Dependencies](https://img.shields.io/badge/dependencies-none-1f2328?style=flat-square)](pyproject.toml)
[![Platform](https://img.shields.io/badge/platform-linux%20%7C%20wsl2-1f2328?style=flat-square)](#install)

**English** · [한국어](README.ko.md)

</div>

---

```console
$ libcjack ./chall

[*] target: chall  (x86_64, 64-bit)
[*] Dockerfile: Dockerfile
    base image  ubuntu:18.04
[*] pulling ubuntu:18.04
[*] creating container (not started)
[+] libc  /lib/x86_64-linux-gnu/libc.so.6
[+] ld    /lib/x86_64-linux-gnu/ld-linux-x86-64.so.2
    GNU C Library (Ubuntu GLIBC 2.27-3ubuntu1) stable release version 2.27.
[*] backup: chall.orig
[+] patched
    interpreter  /home/you/chall/libs/ld-2.27.so
    rpath        $ORIGIN/libs
[*] verifying with ldd:
    linux-vdso.so.1 (0x00007ffd8f3fe000)
    libc.so.6 => /home/you/chall/libs/libc.so.6 (0x00007f2b41e00000)
[+] done.  to revert: cp chall.orig chall
```

That's it. Now debug on your own machine, with your own gdb / pwndbg / pwntools, against the exact libc the remote runs.

<br>

## The problem

You get a pwn challenge with a Dockerfile. To debug it you go inside the container:

```console
$ docker run -it chall bash
# apt-get update && apt-get install -y gdb python3
```

And your libc changes underneath you.

> ### The trap
>
> Not the version number — that still says **2.27**.
>
> The tcache double-free check (`e->key == tcache`) landed upstream in glibc **2.29**. Ubuntu backported it into **2.27** as a security update. So `2.27-3ubuntu1` and `2.27-3ubuntu1.6` are **different libcs reporting the same version**, and one of them quietly kills your heap exploit.
>
> Nothing in `2.27` tells you which one you're holding.

<br>

## The fix

libcjack doesn't diagnose the problem. It removes it.

> **The container is a libc supplier. Nothing gets installed in it, ever.**

`docker create` builds a container without starting it, so `apt` never executes and the libc comes out exactly as the image had it. Debugging happens on your host, where your tools already live.

|                          | Debugging inside the container      | With libcjack                    |
| ------------------------ | ----------------------------------- | -------------------------------- |
| gdb / pwndbg / pwntools  | install them inside, every time     | already on your host             |
| libc you end up with     | whatever `apt` decided today        | exactly what the image shipped   |
| `docker run`             | yes                                 | **never**                        |
| setup per challenge      | repeat from scratch                 | one command                      |

<br>

## Install

```console
$ pipx install git+https://github.com/HYUNSUNG03/libcjack
```

Needs `docker` and `patchelf` on your `PATH`:

```console
$ sudo apt install patchelf        # Debian / Ubuntu
$ sudo pacman -S patchelf          # Arch
$ sudo dnf install patchelf        # Fedora
```

Linux x86_64, or WSL2.

<br>

## Usage

```console
$ libcjack ./chall                                  # use ./Dockerfile next to it
$ libcjack ./chall --from ubuntu:18.04              # name an image directly
$ libcjack ./chall --from ubuntu:bionic-20180426    # pin a dated tag
$ libcjack ./chall -f ./docker/Dockerfile           # point at a Dockerfile
$ libcjack ./chall -f ./Dockerfile --build          # build it first
```

| Flag                         | What it does                                                     |
| ---------------------------- | ---------------------------------------------------------------- |
| `--from IMAGE`               | Image tag or digest to extract from                               |
| `-f`, `--from-dockerfile`    | Dockerfile to read the `FROM` line out of                         |
| `--build`                    | Build the Dockerfile instead of reading its base image            |
| `--libs-dir DIR`             | Where the extracted libraries go — default `libs/` beside the binary |

<br>

<details>
<summary><b>When do I actually need <code>--build</code>?</b></summary>

<br>

Almost never. A typical CTF Dockerfile looks like this:

```dockerfile
FROM ubuntu:18.04
RUN apt-get update && apt-get install -y socat
COPY ./chall /chall
CMD socat tcp-l:1337,fork,reuseaddr exec:/chall
```

Nothing here touches libc, so the base image's libc **is** the remote's libc. libcjack reads the `FROM` line, pulls `ubuntu:18.04`, and skips the build entirely.

You need `--build` only when the Dockerfile changes libc itself — `apt-get upgrade`, `dist-upgrade`, or installing `libc6` outright. libcjack scans for exactly those and warns you:

```console
[!] this Dockerfile contains commands that can move libc: apt-get upgrade
    the base image's libc may differ from the remote. Consider --build.
```

Plain `apt-get update` and `apt-get install` are deliberately *not* flagged — they appear in nearly every Dockerfile and warning on them would be pure noise.

Even with `--build`, libcjack runs **only what the Dockerfile says**. It never injects a command of its own — doing that would recreate the exact contamination this tool exists to prevent.

</details>

<details>
<summary><b>Pinning an older libc</b></summary>

<br>

`ubuntu:18.04` today is a rebuild with every security update applied — including that backported tcache check. If you want the original 2.27, use a dated tag:

```console
$ libcjack ./chall --from ubuntu:bionic-20180426
```

Or pin a digest outright:

```console
$ libcjack ./chall --from ubuntu@sha256:a76d0e9d...
```

</details>

<br>

## How it works

```
Dockerfile ──▶ base image ──▶ docker create ──▶ docker cp ──▶ patchelf ──▶ ./chall
                             (never started)     libc + ld
```

1. Read the binary's ELF header to get its architecture.
2. Resolve the image — from `--from`, or the `FROM` line of a Dockerfile.
3. **`docker create`** — makes a container, does *not* start it.
4. **`docker cp -L`** the libc and ld out, following symlinks (`libc.so.6` is usually a link to `libc-2.27.so`).
5. **`docker rm`** the container.
6. Back the binary up to `<name>.orig`.
7. `patchelf --set-interpreter <libs>/ld-2.27.so --force-rpath --set-rpath '$ORIGIN/libs'`
8. Verify with `ldd`.

A few deliberate choices:

- **The extracted libc keeps the name `libc.so.6`** — that's what `DT_NEEDED` asks for. Rename it and the loader won't find it.
- **rpath is `$ORIGIN`-relative** so you can move the folder. The interpreter has to be absolute; `PT_INTERP` doesn't understand `$ORIGIN`. Move the directory and just re-run libcjack.
- **`--force-rpath`** writes `DT_RPATH` rather than `DT_RUNPATH`, because RUNPATH doesn't apply to transitive dependencies.
- **`.orig` is never overwritten.** A second run would otherwise promote an already-patched binary to "the original" and there'd be no way back.

<br>

## Scope

libcjack does one thing. It does not unstrip symbols, fetch debug sources, generate a `solve.py`, or audit which mitigations your libc has.

If you already have a `libc.so.6` file in hand, [**pwninit**](https://github.com/io12/pwninit) is the better tool and does much more. libcjack exists for the case where all you have is a Dockerfile.

glibc only — musl-based images (Alpine) are not supported.

<br>

## License

MIT
