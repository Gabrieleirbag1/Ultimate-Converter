"""Tests for converter.VectorConverter (inkscape in docker, mocked)."""
import subprocess
from unittest.mock import MagicMock

import ffmpeg
import pytest

import converter
from converter import VectorConverter
from tests.helpers import has_log


@pytest.fixture
def run(mocker):
    return mocker.patch.object(converter.subprocess, "run", return_value=MagicMock(returncode=0))


@pytest.fixture
def ff(mocker):
    stream = MagicMock()
    mocker.patch.object(converter.ffmpeg, "input", return_value=stream)
    return stream


@pytest.mark.parametrize(
    "requested,effective",
    [("jpg", "png"), ("jpeg", "png"), ("bmp", "png"), ("webp", "png"), ("png", "png"),
     ("svg", "svg"), ("pdf", "pdf"), ("eps", "eps"), ("mp4", "mp4")],
)
def test_check_format(isolated_fs, requested, effective):
    c = VectorConverter("drawing.svg", requested, "svg")
    assert c.type_output_file == effective
    assert c.original_type_output_file == requested
    assert c.output_file.endswith(f".{effective}")


def test_vector_to_vector_runs_inkscape(isolated_fs, run):
    c = VectorConverter("drawing.svg", "pdf", "svg")
    assert c.convert() is True
    run.assert_called_once_with(
        ["docker", "exec", "inkscape", "inkscape", c.input_file,
         "--export-type=pdf", f"--export-filename={c.output_file}"],
        check=True,
    )


def test_vector_to_png_no_reconversion(isolated_fs, run, mocker):
    classic = mocker.patch.object(converter, "ClassicConverter")
    c = VectorConverter("drawing.svg", "png", "svg")
    assert c.convert() is True
    classic.assert_not_called()


def test_vector_to_jpg_goes_through_png_then_classic(isolated_fs, run, mocker):
    classic = mocker.patch.object(converter, "ClassicConverter")
    classic.return_value.convert.return_value = True
    classic.return_value.output_file = "/out/drawing_converted_converted.jpg"
    classic.return_value.output_file_name = "drawing_converted_converted.jpg"
    c = VectorConverter("drawing.svg", "jpg", "svg")
    png_path = c.output_file
    assert c.convert() is True
    assert "--export-type=png" in run.call_args.args[0]
    classic.assert_called_once_with(png_path, "jpg")
    assert c.output_file == "/out/drawing_converted_converted.jpg"
    assert c.output_file_name == "drawing_converted_converted.jpg"


def test_vector_to_jpg_reconversion_failure(isolated_fs, run, mocker, logs):
    classic = mocker.patch.object(converter, "ClassicConverter")
    classic.return_value.convert.return_value = False
    assert VectorConverter("drawing.svg", "jpg", "svg").convert() is False
    assert has_log(logs(), "ERROR", "Error converting file")


def test_image_input_not_png_is_converted_to_png_first(isolated_fs, run, ff):
    c = VectorConverter("photo.jpg", "svg", "jpg")
    assert c.convert() is True
    assert c.input_file.endswith("photo_converted.png")
    ff.output.assert_called_once()
    cmd = run.call_args.args[0]
    assert cmd[4] == c.input_file


def test_png_input_skips_png_step(isolated_fs, run, ff):
    c = VectorConverter("photo.png", "svg", "png")
    assert c.convert() is True
    ff.output.assert_not_called()


def test_convert_to_png_failure_aborts(isolated_fs, run, ff, logs):
    ff.output.return_value.run.side_effect = ffmpeg.Error("ffmpeg", b"", b"bad image")
    assert VectorConverter("photo.jpg", "svg", "jpg").convert() is False
    run.assert_not_called()
    assert has_log(logs(), "ERROR", "bad image")


def test_convert_to_png_failure_without_stderr(isolated_fs, ff, logs):
    ff.output.return_value.run.side_effect = ffmpeg.Error("ffmpeg", b"", None)
    c = VectorConverter("photo.jpg", "svg", "jpg")
    assert c.convert_to_png() is False


def test_inkscape_failure_returns_false(isolated_fs, run, logs):
    run.side_effect = subprocess.CalledProcessError(1, "docker")
    assert VectorConverter("d.svg", "pdf", "svg").convert() is False
    assert has_log(logs(), "ERROR", "subprocess")


def test_unexpected_error_returns_false(isolated_fs, run, logs):
    run.side_effect = FileNotFoundError("docker not installed")
    assert VectorConverter("d.svg", "pdf", "svg").convert() is False
    assert has_log(logs(), "ERROR", "docker not installed")
