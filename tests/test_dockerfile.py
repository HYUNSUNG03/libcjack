"""Dockerfile parsing. Runs without a Docker daemon."""

from pathlib import Path

import pytest

from libcjack.dockerfile import parse_base_image, scan_libc_risk
from libcjack.errors import LibcjackError


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "Dockerfile"
    path.write_text(text, encoding="utf-8")
    return path


def test_simple_from(tmp_path):
    path = write(tmp_path, "FROM ubuntu:18.04\nCMD [\"/chall\"]\n")
    assert parse_base_image(path) == "ubuntu:18.04"


def test_comments_and_blank_lines_ignored(tmp_path):
    path = write(tmp_path, "# challenge image\n\n  from  ubuntu:20.04  \n")
    assert parse_base_image(path) == "ubuntu:20.04"


def test_platform_flag_stripped(tmp_path):
    path = write(tmp_path, "FROM --platform=linux/amd64 ubuntu:22.04\n")
    assert parse_base_image(path) == "ubuntu:22.04"


def test_multistage_uses_final_stage(tmp_path):
    path = write(
        tmp_path,
        "FROM golang:1.21 AS builder\n"
        "RUN go build -o /app\n"
        "FROM ubuntu:18.04\n"
        "COPY --from=builder /app /app\n",
    )
    assert parse_base_image(path) == "ubuntu:18.04"


def test_final_stage_referencing_earlier_stage_resolves(tmp_path):
    path = write(
        tmp_path,
        "FROM ubuntu:18.04 AS base\nRUN echo hi\nFROM base\nCMD [\"/chall\"]\n",
    )
    assert parse_base_image(path) == "ubuntu:18.04"


def test_arg_substitution(tmp_path):
    path = write(tmp_path, "ARG TAG=18.04\nFROM ubuntu:${TAG}\n")
    assert parse_base_image(path) == "ubuntu:18.04"


def test_line_continuation_does_not_swallow_from(tmp_path):
    path = write(
        tmp_path,
        "FROM ubuntu:18.04\n"
        "RUN apt-get update && \\\n"
        "    apt-get install -y socat\n",
    )
    assert parse_base_image(path) == "ubuntu:18.04"


def test_missing_from_raises(tmp_path):
    path = write(tmp_path, "RUN echo nope\n")
    with pytest.raises(LibcjackError):
        parse_base_image(path)


def test_missing_file_raises(tmp_path):
    with pytest.raises(LibcjackError):
        parse_base_image(tmp_path / "nope")


def test_plain_install_is_not_flagged(tmp_path):
    """apt-get update/install alone does not move libc; warning would be noise."""
    path = write(
        tmp_path, "FROM ubuntu:18.04\nRUN apt-get update && apt-get install -y socat\n"
    )
    assert scan_libc_risk(path) == []


def test_upgrade_is_flagged(tmp_path):
    path = write(tmp_path, "FROM ubuntu:18.04\nRUN apt-get update && apt-get upgrade -y\n")
    assert "apt-get upgrade" in scan_libc_risk(path)


def test_explicit_libc6_is_flagged(tmp_path):
    path = write(tmp_path, "FROM ubuntu:18.04\nRUN apt-get install -y libc6\n")
    assert "explicit libc6 install" in scan_libc_risk(path)


def test_risk_only_scans_run_lines(tmp_path):
    path = write(tmp_path, "FROM ubuntu:18.04\n# do not apt-get upgrade\nCMD [\"/chall\"]\n")
    assert scan_libc_risk(path) == []
