"""Tests for src/logs.py."""
import pytest

from logs import LogColors, log


@pytest.mark.parametrize(
    "level,color",
    [
        ("INFO", LogColors.OKGREEN),
        ("WARNING", LogColors.WARNING),
        ("ERROR", LogColors.FAIL),
        ("DEBUG", LogColors.OKCYAN),
        ("CRITICAL", LogColors.HEADER),
    ],
)
def test_known_levels_use_their_color(capsys, level, color):
    log("hello", level)
    out = capsys.readouterr().out
    assert out == f"{color}[{level}] hello{LogColors.ENDC}\n"


def test_default_level_is_info(capsys):
    log("default")
    assert capsys.readouterr().out == f"{LogColors.OKGREEN}[INFO] default{LogColors.ENDC}\n"


@pytest.mark.parametrize("level", ["TRACE", "info", "", None])
def test_unknown_level_falls_back_to_reset_color(capsys, level):
    log("msg", level)
    out = capsys.readouterr().out
    assert out.startswith(LogColors.ENDC)
    assert f"[{level}] msg" in out
    assert out.endswith(LogColors.ENDC + "\n")


def test_non_string_message_is_printed(capsys):
    log(["a", "b"], "DEBUG")
    assert "['a', 'b']" in capsys.readouterr().out


def test_log_does_not_raise_on_unicode(capsys):
    log("émoji 🎵 ✓", "INFO")
    assert "émoji 🎵 ✓" in capsys.readouterr().out


def test_color_constants_are_ansi_sequences():
    for name in ("HEADER", "OKBLUE", "OKCYAN", "OKGREEN", "WARNING", "FAIL", "ENDC", "BOLD", "UNDERLINE"):
        value = getattr(LogColors, name)
        assert value.startswith("\033[") and value.endswith("m")
