"""Tests for converter.ImageToVectorConverter (autotrace in docker, mocked)."""
import os
from unittest.mock import MagicMock

import pytest

import converter
from converter import ImageToVectorConverter
from tests.helpers import has_log
from utils import AUTOTRACE_VECTOR


@pytest.fixture
def bmp_ok(mocker, isolated_fs):
    """ClassicConverter(…, 'bmp') succeeds and produces a real bmp file."""
    bmp = isolated_fs.output / "img_converted.bmp"

    def factory(src, fmt):
        assert fmt == "bmp"
        inst = MagicMock()
        inst.output_file = str(bmp)

        def convert():
            bmp.write_bytes(b"BM")
            return True

        inst.convert.side_effect = convert
        return inst

    return mocker.patch.object(converter, "ClassicConverter", side_effect=factory), bmp


@pytest.fixture
def run(mocker):
    return mocker.patch.object(converter.subprocess, "run", return_value=MagicMock(returncode=0))


@pytest.mark.parametrize("fmt", sorted(AUTOTRACE_VECTOR))
def test_autotrace_command_for_every_format(isolated_fs, bmp_ok, run, fmt):
    _, bmp = bmp_ok
    c = ImageToVectorConverter("img.png", fmt)
    assert c.convert() is True
    cmd = run.call_args.args[0]
    script_dir = os.path.dirname(os.path.realpath(converter.__file__))
    assert cmd[:8] == ["docker", "run", "--rm", "-v", f"{script_dir}:{script_dir}", "-w", script_dir, "autotrace"]
    assert cmd[cmd.index("-color-count") + 1] == str(AUTOTRACE_VECTOR[fmt])
    assert cmd[cmd.index("-output-format") + 1] == fmt
    assert cmd[cmd.index("-output-file") + 1] == c.output_file
    assert str(bmp) in cmd
    assert "-preserve-width" in cmd
    assert not bmp.exists(), "intermediate bmp must be removed"


def test_input_is_converted_to_bmp_from_uploads(isolated_fs, bmp_ok, run):
    factory, _ = bmp_ok
    c = ImageToVectorConverter("img.png", "svg")
    c.convert()
    factory.assert_called_once_with(c.input_file, "bmp")


def test_bmp_failure_returns_false(isolated_fs, mocker, run, logs):
    classic = mocker.patch.object(converter, "ClassicConverter")
    classic.return_value.convert.return_value = False
    assert ImageToVectorConverter("img.png", "svg").convert() is False
    run.assert_not_called()
    assert has_log(logs(), "ERROR", "Error converting file")


def test_unexpected_error_returns_false(isolated_fs, bmp_ok, run, logs):
    run.side_effect = FileNotFoundError("no docker")
    assert ImageToVectorConverter("img.png", "svg").convert() is False
    assert has_log(logs(), "ERROR", "no docker")


def test_unknown_autotrace_format_returns_false(isolated_fs, bmp_ok, run):
    assert ImageToVectorConverter("img.png", "xyz").convert() is False
    run.assert_not_called()


def test_autotrace_failure_returns_false_and_cleans_bmp(isolated_fs, bmp_ok, run):
    import subprocess

    _, bmp = bmp_ok
    run.side_effect = subprocess.CalledProcessError(1, "docker")
    assert ImageToVectorConverter("img.png", "svg").convert() is False
    assert not bmp.exists()


def test_autotrace_is_checked(isolated_fs, bmp_ok, run):
    ImageToVectorConverter("img.png", "svg").convert()
    assert run.call_args.kwargs == {"check": True}
