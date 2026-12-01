"""Small helpers shared by test modules (import with ``from tests.helpers import ...``)."""
import re
import shutil
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
HAS_7Z = any(shutil.which(b) for b in ("7z", "7za", "7zr"))

requires_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg/ffprobe not installed")
requires_7z = pytest.mark.skipif(not HAS_7Z, reason="7z not installed")

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def has_log(lines, level, fragment=""):
    """True when a captured log line has the given level and contains ``fragment``."""
    return any(line.startswith(f"[{level}]") and fragment in line for line in lines)


def known_bug(reason):
    """Strict xfail documenting an existing bug; turns red (XPASS) once fixed."""

    def deco(fn):
        return pytest.mark.known_bug(pytest.mark.xfail(strict=True, reason=reason)(fn))

    return deco
