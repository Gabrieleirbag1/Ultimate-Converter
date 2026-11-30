"""Tests for converter.BaseConverter (paths and unique names)."""
import os

import converter
from converter import BaseConverter


def test_creates_output_dir_if_missing(isolated_fs):
    import shutil

    shutil.rmtree(isolated_fs.output)
    BaseConverter("a.mp3", "wav")
    assert isolated_fs.output.is_dir()


def test_paths(isolated_fs):
    c = BaseConverter("song.mp3", "wav")
    assert c.input_dir == str(isolated_fs.uploads)
    assert c.output_dir == str(isolated_fs.output)
    assert c.input_file == os.path.join(str(isolated_fs.uploads), "song.mp3")
    assert c.output_file == os.path.join(str(isolated_fs.output), "song_converted.wav")
    assert c.output_file_name == "song_converted.wav"
    assert c.type_output_file == "wav"


def test_only_last_extension_is_dropped(isolated_fs):
    c = BaseConverter("my.song.v2.mp3", "wav")
    assert c.output_file_name == "my.song.v2_converted.wav"


def test_absolute_input_path_is_kept(isolated_fs, tmp_path):
    src = str(tmp_path / "elsewhere" / "clip.mp4")
    c = BaseConverter(src, "avi")
    assert c.input_file == src
    # base name keeps the directory, output lands next to the input
    assert c.output_file == os.path.join(str(tmp_path / "elsewhere"), "clip_converted.avi")


def test_input_without_extension(isolated_fs):
    c = BaseConverter("noext", "mp3")
    assert c.output_file_name == "noext_converted.mp3"


def test_unique_output_name_on_collision(isolated_fs, monkeypatch):
    (isolated_fs.output / "a_converted.wav").write_bytes(b"")
    (isolated_fs.output / "a_converted_5.wav").write_bytes(b"")
    seq = iter([5, 6])
    monkeypatch.setattr(converter.random, "randint", lambda a, b: next(seq))
    c = BaseConverter("a.mp3", "wav")
    assert c.output_file_name == "a_converted_6.wav"


def test_get_unique_output_file_with_double_extension(isolated_fs):
    c = BaseConverter("a.zip", "tar.gz")
    assert c.output_file_name == "a_converted.tar.gz"
