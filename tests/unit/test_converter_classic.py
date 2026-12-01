"""Tests for converter.ClassicConverter with ffmpeg-python mocked."""
from unittest.mock import MagicMock

import ffmpeg
import pytest

import converter
from converter import ClassicConverter
from tests.helpers import has_log


@pytest.fixture
def ff(mocker):
    """Mock the fluent ffmpeg API: ffmpeg.input(...).output(...).run(...)."""
    stream = MagicMock(name="input_stream")
    out = MagicMock(name="output_stream")
    stream.output.return_value = out
    mocker.patch.object(converter.ffmpeg, "input", return_value=stream)
    return stream, out


@pytest.mark.parametrize("target", ["mp3", "ogg", "flac", "wav", "m4a", "opus"])
def test_audio_output_drops_video(isolated_fs, ff, target):
    stream, _ = ff
    c = ClassicConverter("clip.mp4", target)
    assert c.convert() is True
    stream.output.assert_called_once_with(c.output_file, vn=None, strict="-2")


def test_generic_conversion_uses_strict_experimental(isolated_fs, ff):
    stream, out = ff
    c = ClassicConverter("song.wav", "avi")
    assert c.convert() is True
    converter.ffmpeg.input.assert_called_once_with(c.input_file)
    stream.output.assert_called_once_with(c.output_file, strict="-2")
    out.run.assert_called_once_with(capture_stdout=True, capture_stderr=True)


@pytest.mark.parametrize("target", ["png", "jpg", "bmp", "webp"])
def test_gif_to_image_keeps_only_first_frame(isolated_fs, ff, target):
    stream, _ = ff
    c = ClassicConverter("anim.gif", target)
    assert c.convert() is True
    stream.output.assert_called_once_with(c.output_file, vframes=1)


@pytest.mark.parametrize("src", ["clip.mp4", "clip.webm", "photo.jpg"])
def test_any_input_to_still_image_keeps_one_frame(isolated_fs, ff, src):
    stream, _ = ff
    c = ClassicConverter(src, "png")
    assert c.convert() is True
    stream.output.assert_called_once_with(c.output_file, vframes=1)


@pytest.mark.parametrize("src", ["clip.mp4", "anim.gif"])
def test_gif_output_stays_animated(isolated_fs, ff, src):
    stream, _ = ff
    c = ClassicConverter(src, "gif")
    assert c.convert() is True
    stream.output.assert_called_once_with(c.output_file, strict="-2")


def test_gif_to_video_is_generic(isolated_fs, ff):
    stream, _ = ff
    c = ClassicConverter("anim.gif", "mp4")
    assert c.convert() is True
    stream.output.assert_called_once_with(c.output_file, strict="-2")


def test_success_is_logged(isolated_fs, ff, logs):
    ClassicConverter("a.wav", "mp3").convert()
    assert has_log(logs(), "INFO", "a_converted.mp3")


def test_ffmpeg_error_returns_false_and_logs_stderr(isolated_fs, ff, logs):
    _, out = ff
    out.run.side_effect = ffmpeg.Error("ffmpeg", b"", b"Invalid data found")
    assert ClassicConverter("a.wav", "mp3").convert() is False
    assert has_log(logs(), "ERROR", "Invalid data found")


def test_ffmpeg_error_without_stderr(isolated_fs, ff, logs):
    _, out = ff
    out.run.side_effect = ffmpeg.Error("ffmpeg", b"", None)
    assert ClassicConverter("a.wav", "mp3").convert() is False
    assert has_log(logs(), "ERROR", "Error converting file")


def test_unexpected_exception_returns_false(isolated_fs, ff, logs):
    _, out = ff
    out.run.side_effect = OSError("disk full")
    assert ClassicConverter("a.wav", "mp3").convert() is False
    assert has_log(logs(), "ERROR", "disk full")


@pytest.mark.parametrize(
    "w,h,x,expected",
    [(1920, 1080, 16, (1920, 1072)), (64, 48, 16, (64, 48)), (100, 33, 16, (96, 32)), (101, 99, 2, (100, 98))],
)
def test_convert_xbit_rounds_down_to_multiple(isolated_fs, mocker, w, h, x, expected):
    mocker.patch.object(
        converter.ffmpeg,
        "probe",
        return_value={"streams": [{"codec_type": "audio"}, {"codec_type": "video", "width": w, "height": h}]},
    )
    assert ClassicConverter("v.mp4", "rm").convert_xbit(x) == expected


def test_convert_xbit_without_video_stream_raises(isolated_fs, mocker):
    mocker.patch.object(converter.ffmpeg, "probe", return_value={"streams": [{"codec_type": "audio"}]})
    with pytest.raises(TypeError):
        ClassicConverter("a.mp3", "rm").convert_xbit(16)


def test_rm_output_scales_to_multiple_of_16(isolated_fs, ff, mocker):
    stream, _ = ff
    mocker.patch.object(
        converter.ffmpeg, "probe",
        return_value={"streams": [{"codec_type": "video", "width": 100, "height": 50}]},
    )
    c = ClassicConverter("v.mp4", "rm")
    assert c.convert() is True
    stream.output.assert_called_once_with(c.output_file, vf="scale=96:48", strict="-2")
