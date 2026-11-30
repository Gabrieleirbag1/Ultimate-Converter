"""Tests for src/base_downloader.py."""
import os
import re

import pytest

import base_downloader
from base_downloader import BaseDownloader
from tests.helpers import has_log


@pytest.fixture
def dl(tmp_path):
    return BaseDownloader("https://example.com/x", str(tmp_path), "mp3")


def test_init(dl, tmp_path):
    assert (dl.url, dl.output_path, dl.format, dl.medias_list) == (
        "https://example.com/x", str(tmp_path), "mp3", []
    )


class TestGenerateFileName:
    def test_basic(self, dl, tmp_path):
        dl.generate_file_name("video.mp4", "mp4")
        assert dl.final_file_name == os.path.join(str(tmp_path), "video.mp4")

    def test_only_last_extension_is_removed(self, dl, tmp_path):
        dl.generate_file_name("my.cool.video.webm", "mp4")
        assert os.path.basename(dl.final_file_name) == "my.cool.video.mp4"

    def test_name_without_extension(self, dl):
        dl.generate_file_name("shortcode", "jpg")
        assert os.path.basename(dl.final_file_name) == "shortcode.jpg"

    @pytest.mark.parametrize("char", list('|:*?"<>\\/'))
    def test_forbidden_characters(self, dl, char):
        dl.generate_file_name(f"a{char}b", "mp4")
        assert os.path.basename(dl.final_file_name) == "a_b.mp4"

    @pytest.mark.parametrize("name", ["", "   ", ".mp4", "\t"])
    def test_empty_or_blank_name_gets_random_name(self, dl, name):
        dl.generate_file_name(name, "mp4")
        base = os.path.basename(dl.final_file_name)
        assert re.fullmatch(r"[A-Z0-9]{10}\.mp4", base), base

    def test_truncated_to_50_chars(self, dl):
        dl.generate_file_name("x" * 120 + ".mp4", "mp4")
        assert os.path.basename(dl.final_file_name) == "x" * 50 + ".mp4"

    def test_exactly_50_chars_is_kept(self, dl):
        dl.generate_file_name("y" * 50, "mp4")
        assert os.path.basename(dl.final_file_name) == "y" * 50 + ".mp4"

    def test_unique_when_file_exists(self, dl, tmp_path, monkeypatch):
        (tmp_path / "clip.mp4").write_bytes(b"")
        monkeypatch.setattr(base_downloader.random, "randint", lambda a, b: 42)
        dl.generate_file_name("clip", "mp4")
        assert os.path.basename(dl.final_file_name) == "clip_42.mp4"


def test_get_unique_output_file_loops_until_free(dl, tmp_path, monkeypatch):
    (tmp_path / "a.mp3").write_bytes(b"")
    (tmp_path / "a_1.mp3").write_bytes(b"")
    seq = iter([1, 1, 7])
    monkeypatch.setattr(base_downloader.random, "randint", lambda a, b: next(seq))
    assert dl.get_unique_output_file("a", "mp3") == os.path.join(str(tmp_path), "a_7.mp3")


class TestConvertFile:
    def test_same_extension_does_nothing(self, dl, mocker, tmp_path):
        conv = mocker.patch.object(base_downloader, "ClassicConverter")
        dl.final_file_name = str(tmp_path / "a.mp3")
        dl.convert_file("mp3")
        conv.assert_not_called()
        assert dl.final_file_name == str(tmp_path / "a.mp3")

    def test_different_extension_converts_and_removes_original(self, dl, mocker, tmp_path):
        original = tmp_path / "a.wav"
        original.write_bytes(b"wav")
        conv = mocker.patch.object(base_downloader, "ClassicConverter")
        conv.return_value.convert.return_value = True
        conv.return_value.output_file = "/out/a_converted.mp3"
        dl.final_file_name = str(original)
        dl.convert_file("wav")
        conv.assert_called_once_with(str(original), "mp3")
        assert not original.exists()
        assert dl.final_file_name == "/out/a_converted.mp3"

    def test_conversion_failure_is_logged(self, dl, mocker, tmp_path, logs):
        conv = mocker.patch.object(base_downloader, "ClassicConverter")
        conv.return_value.convert.return_value = False
        conv.return_value.output_file = "/out/x.mp3"
        original = tmp_path / "a.wav"
        original.write_bytes(b"wav")
        dl.final_file_name = str(original)
        with pytest.raises(RuntimeError, match="Could not convert a.wav to mp3"):
            dl.convert_file("wav")
        assert has_log(logs(), "ERROR", "Error converting file")
        assert original.exists(), "original kept when conversion fails"
