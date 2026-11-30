"""Real ffmpeg conversions through ClassicConverter / VectorConverter.convert_to_png."""
import ffmpeg
import pytest
from PIL import Image

from converter import ClassicConverter, ManageConversion, VectorConverter
from tests.helpers import requires_ffmpeg

pytestmark = requires_ffmpeg


def _probe(path):
    return ffmpeg.probe(path)


def _codecs(path):
    return {s["codec_type"]: s["codec_name"] for s in _probe(path)["streams"]}


@pytest.mark.parametrize(
    "target,codec",
    [("mp3", "mp3"), ("flac", "flac"), ("ogg", "vorbis"), ("aac", "aac"), ("opus", "opus"), ("m4a", "aac")],
)
def test_wav_to_audio(upload, target, codec):
    name = upload("wav")
    c = ClassicConverter(name, target)
    assert c.convert() is True
    info = _probe(c.output_file)
    assert info["streams"][0]["codec_name"] == codec
    assert float(info["format"]["duration"]) == pytest.approx(1.0, abs=0.15)


@pytest.mark.parametrize("target", ["avi", "mkv", "webm", "mov", "mp4"])
def test_mp4_to_video(upload, target):
    name = upload("mp4")
    c = ClassicConverter(name, target)
    assert c.convert() is True
    codecs = _codecs(c.output_file)
    assert "video" in codecs
    assert "audio" in codecs


@pytest.mark.parametrize("target,codec", [("mp3", "mp3"), ("ogg", "vorbis"), ("flac", "flac"), ("wav", "pcm_s16le")])
def test_mp4_to_audio_extracts_audio_only(upload, target, codec):
    c = ClassicConverter(upload("mp4"), target)
    assert c.convert() is True
    assert _codecs(c.output_file) == {"audio": codec}


@pytest.mark.parametrize("target,pil_format", [("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")])
def test_video_to_still_image(upload, target, pil_format):
    c = ClassicConverter(upload("mp4"), target)
    assert c.convert() is True
    with Image.open(c.output_file) as im:
        assert im.format == pil_format
        assert im.size == (64, 48)


def test_mp4_to_gif(upload):
    c = ClassicConverter(upload("mp4"), "gif")
    assert c.convert() is True
    with Image.open(c.output_file) as im:
        assert im.format == "GIF"


@pytest.mark.parametrize(
    "src,target,pil_format",
    [("png", "jpg", "JPEG"), ("jpg", "png", "PNG"), ("png", "bmp", "BMP"), ("jpg", "webp", "WEBP"),
     ("bmp", "tiff", "TIFF"), ("png", "tga", "TGA")],
)
def test_image_to_image(upload, src, target, pil_format):
    c = ClassicConverter(upload(src), target)
    assert c.convert() is True
    with Image.open(c.output_file) as im:
        assert im.format == pil_format
        assert im.size == (64, 48)


def test_animated_gif_to_png_keeps_first_frame(upload):
    c = ClassicConverter(upload("gif"), "png")
    assert c.convert() is True
    with Image.open(c.output_file) as im:
        assert im.format == "PNG"
        assert getattr(im, "n_frames", 1) == 1
        r, g, b = im.convert("RGB").getpixel((5, 5))
        assert r > 200 and g < 50 and b < 50, "first (red) frame expected"


def test_corrupt_input_returns_false(upload):
    c = ClassicConverter(upload("corrupt_mp4"), "avi")
    assert c.convert() is False


def test_missing_input_returns_false(isolated_fs):
    assert ClassicConverter("does_not_exist.wav", "mp3").convert() is False


def test_convert_xbit_on_real_video(upload):
    c = ClassicConverter(upload("mp4"), "rm")
    assert c.convert_xbit(16) == (64, 48)
    assert c.convert_xbit(10) == (60, 40)


def test_vector_convert_to_png_real(upload):
    v = VectorConverter(upload("jpg"), "svg", "jpg")
    assert v.convert_to_png() is True
    with Image.open(v.input_file) as im:
        assert im.format == "PNG"


def test_manage_conversion_real_classic(upload):
    mc = ManageConversion(upload("wav"), "mp3", "wav")
    assert mc.converter.convert() is True


def test_conversion_in_a_job_reports_real_progress(upload, job, mocker):
    """Inside a background job, ffmpeg's -progress output drives the progress bar."""
    spy = mocker.spy(job, "update")
    name = upload("mp4")
    c = ClassicConverter(name, "webm")
    assert c.convert() is True
    assert "video" in _codecs(c.output_file)
    percents = [c.args[1] for c in spy.call_args_list if len(c.args) > 1 and c.args[1] is not None]
    assert percents[0] == 0 and percents[-1] == 1.0
    assert percents == sorted(percents)
    assert job.stage == "Converting"


def test_failed_conversion_in_a_job_returns_false(isolated_fs, job, logs):
    (isolated_fs.uploads / "broken.mp4").write_bytes(b"not a video")
    assert ClassicConverter("broken.mp4", "webm").convert() is False
