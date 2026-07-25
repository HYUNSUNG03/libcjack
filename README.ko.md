<div align="center">

# libcjack

**도커 이미지에서 `libc`와 `ld`를 그대로 꺼내 pwn 바이너리에 `patchelf` 합니다.**

*컨테이너는 단 한 번도 실행되지 않습니다.*

[![License](https://img.shields.io/badge/license-MIT-1f2328?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9+-1f2328?style=flat-square)](pyproject.toml)
[![Dependencies](https://img.shields.io/badge/dependencies-none-1f2328?style=flat-square)](pyproject.toml)
[![Platform](https://img.shields.io/badge/platform-linux%20%7C%20wsl2-1f2328?style=flat-square)](#설치)

[English](README.md) · **한국어**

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

끝입니다. 이제 내 컴퓨터에서, 내 gdb / pwndbg / pwntools로, 원격과 **똑같은 libc**를 상대로 디버깅하면 됩니다.

<br>

## 문제

Dockerfile이 딸린 pwn 챌린지를 받았습니다. 디버깅하려고 컨테이너에 들어갑니다:

```console
$ docker run -it chall bash
# apt-get update && apt-get install -y gdb python3
```

그리고 libc가 발밑에서 바뀝니다.

> ### 함정
>
> 버전 번호는 안 바뀝니다. 여전히 **2.27**이라고 나옵니다.
>
> tcache double free 방어(`e->key == tcache`)는 upstream glibc **2.29**에서 들어갔습니다. 그런데 우분투가 이걸 보안 업데이트로 **2.27에 백포트**했습니다. 그래서 `2.27-3ubuntu1`과 `2.27-3ubuntu1.6`은 **같은 버전을 대답하는 서로 다른 libc**이고, 그중 하나는 힙 익스플로잇을 조용히 죽입니다.
>
> `2.27`이라는 숫자만 봐서는 내가 어느 쪽을 들고 있는지 알 방법이 없습니다.

<br>

## 해결

libcjack은 이 문제를 진단하지 않습니다. 없앱니다.

> **컨테이너는 libc 공급처일 뿐입니다. 그 안에는 아무것도 설치하지 않습니다.**

`docker create`는 컨테이너를 만들기만 하고 실행하지 않습니다. 그래서 `apt`가 한 줄도 돌지 않고, 이미지가 갖고 있던 libc가 손상 없이 그대로 나옵니다. 디버깅은 도구가 이미 깔려 있는 내 호스트에서 합니다.

|                          | 컨테이너 안에서 디버깅              | libcjack                         |
| ------------------------ | ----------------------------------- | -------------------------------- |
| gdb / pwndbg / pwntools  | 매번 안에 설치                       | 이미 호스트에 있음                |
| 결국 손에 쥐는 libc      | 오늘 `apt`가 정해주는 것             | 이미지가 갖고 있던 그것            |
| `docker run`             | 함                                   | **안 함**                         |
| 챌린지마다 세팅          | 처음부터 반복                        | 명령 하나                         |

<br>

## 설치

```console
$ pipx install git+https://github.com/HYUNSUNG03/libcjack
```

`PATH`에 `docker`와 `patchelf`가 있어야 합니다:

```console
$ sudo apt install patchelf        # Debian / Ubuntu
$ sudo pacman -S patchelf          # Arch
$ sudo dnf install patchelf        # Fedora
```

리눅스 x86_64, 또는 WSL2.

<br>

## 사용법

```console
$ libcjack ./chall                                  # 옆에 있는 Dockerfile 사용
$ libcjack ./chall --from ubuntu:18.04              # 이미지 직접 지정
$ libcjack ./chall --from ubuntu:bionic-20180426    # 날짜 태그로 고정
$ libcjack ./chall -f ./docker/Dockerfile           # Dockerfile 경로 지정
$ libcjack ./chall -f ./Dockerfile --build          # 빌드해서 사용
```

| 플래그                       | 하는 일                                                       |
| ---------------------------- | ------------------------------------------------------------- |
| `--from IMAGE`               | libc를 꺼낼 이미지 태그 또는 digest                            |
| `-f`, `--from-dockerfile`    | `FROM` 줄을 읽어올 Dockerfile                                  |
| `--build`                    | 베이스 이미지를 읽는 대신 Dockerfile을 실제로 빌드              |
| `--libs-dir DIR`             | 추출한 라이브러리를 놓을 폴더 — 기본값은 바이너리 옆의 `libs/` |

<br>

<details>
<summary><b><code>--build</code>는 언제 필요한가?</b></summary>

<br>

거의 필요 없습니다. 전형적인 CTF Dockerfile은 이렇게 생겼습니다:

```dockerfile
FROM ubuntu:18.04
RUN apt-get update && apt-get install -y socat
COPY ./chall /chall
CMD socat tcp-l:1337,fork,reuseaddr exec:/chall
```

여기서 libc를 건드리는 건 아무것도 없습니다. 그러니 베이스 이미지의 libc가 **곧 원격의 libc**입니다. libcjack은 `FROM` 줄만 읽고 `ubuntu:18.04`를 pull한 다음, 빌드는 통째로 건너뜁니다.

`--build`가 필요한 건 Dockerfile이 libc 자체를 바꾸는 경우뿐입니다 — `apt-get upgrade`, `dist-upgrade`, 또는 `libc6` 직접 설치. libcjack은 정확히 이것들만 찾아서 경고합니다:

```console
[!] this Dockerfile contains commands that can move libc: apt-get upgrade
    the base image's libc may differ from the remote. Consider --build.
```

평범한 `apt-get update`와 `apt-get install`은 **일부러 경고하지 않습니다.** 거의 모든 Dockerfile에 있어서 경고해봐야 노이즈만 됩니다.

`--build`를 써도 libcjack은 **Dockerfile이 시키는 것만** 실행합니다. 자기 명령을 끼워넣는 일은 없습니다 — 그러는 순간 이 도구가 막으려던 바로 그 오염이 되니까요.

</details>

<details>
<summary><b>옛날 libc로 고정하기</b></summary>

<br>

지금 받는 `ubuntu:18.04`는 보안 업데이트가 전부 들어간 재빌드입니다 — 그 백포트된 tcache 체크를 포함해서요. 2018년 원본 2.27을 원한다면 날짜 태그를 쓰세요:

```console
$ libcjack ./chall --from ubuntu:bionic-20180426
```

digest로 아예 못박아도 됩니다:

```console
$ libcjack ./chall --from ubuntu@sha256:a76d0e9d...
```

</details>

<br>

## 동작 방식

```
Dockerfile ──▶ base image ──▶ docker create ──▶ docker cp ──▶ patchelf ──▶ ./chall
                              (실행 안 함)        libc + ld
```

1. 바이너리의 ELF 헤더를 읽어 아키텍처를 판별한다.
2. 어느 이미지를 쓸지 정한다 — `--from`, 또는 Dockerfile의 `FROM` 줄.
3. **`docker create`** — 컨테이너를 만들되 *실행하지 않는다.*
4. **`docker cp -L`** 로 libc와 ld를 꺼낸다. 심볼릭 링크를 따라간다 (`libc.so.6`는 보통 `libc-2.27.so`로 가는 링크다).
5. **`docker rm`** 으로 컨테이너를 지운다.
6. 바이너리를 `<이름>.orig`로 백업한다.
7. `patchelf --set-interpreter <libs>/ld-2.27.so --force-rpath --set-rpath '$ORIGIN/libs'`
8. `ldd`로 검증한다.

의도적으로 정한 것들:

- **추출한 libc의 이름은 `libc.so.6` 그대로.** `DT_NEEDED`가 그 이름을 요구합니다. 바꾸면 로더가 못 찾습니다.
- **rpath는 `$ORIGIN` 상대경로**라 폴더를 옮겨도 됩니다. 인터프리터는 절대경로일 수밖에 없습니다 — `PT_INTERP`는 `$ORIGIN`을 모릅니다. 폴더를 옮겼으면 libcjack을 다시 돌리면 됩니다.
- **`--force-rpath`** 로 `DT_RUNPATH` 대신 `DT_RPATH`를 씁니다. RUNPATH는 전이 의존성에 적용되지 않기 때문입니다.
- **`.orig`는 덮어쓰지 않습니다.** 두 번째 실행에서 덮어쓰면 이미 패치된 바이너리가 '원본'이 되어버려 되돌릴 방법이 사라집니다.

<br>

## 범위

libcjack은 한 가지만 합니다. 심볼 unstrip, 디버그 소스 확보, `solve.py` 생성, libc 미티게이션 검사 같은 건 하지 않습니다.

`libc.so.6` 파일을 이미 손에 갖고 있다면 [**pwninit**](https://github.com/io12/pwninit)이 더 나은 도구이고 훨씬 많은 걸 해줍니다. libcjack은 **가진 게 Dockerfile뿐일 때**를 위한 도구입니다.

glibc만 지원합니다 — musl 기반 이미지(Alpine)는 지원하지 않습니다.

<br>

## 라이선스

MIT
