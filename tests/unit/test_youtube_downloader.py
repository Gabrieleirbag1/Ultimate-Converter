"""Tests for youtube_downloader.YoutubeDownloader (yt-dlp mocked)."""
import os
from unittest.mock import MagicMock

import pytest

import youtube_downloader as ytmod
from tests.helpers import has_log, known_bug
from youtube_downloader import YoutubeDownloader


class FakeYDL:
    """Minimal stand-in for yt_dlp.YoutubeDL used as a context manager."""

    instances = []

    def __init__(self, opts, info=None, filenames=None):
        self.opts = opts
        self.info = info
        self.filenames = filenames or {}
        FakeYDL.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        self.extracted = (url, download)
        return self.info

    def prepare_filename(self, info):
        return self.filenames[info["id"]]


@pytest.fixture
def ydl_factory(monkeypatch):
    FakeYDL.instances = []

    def install(info, filenames):
        monkeypatch.setattr(ytmod, "YoutubeDL", lambda opts: FakeYDL(opts, info, filenames))
        return FakeYDL.instances

    return install


@pytest.fixture
def classic(mocker):
    m = mocker.patch.object(ytmod, "ClassicConverter")
    m.return_value.convert.return_value = True
    m.return_value.output_file = "/out/converted.mp3"
    return m


def test_defaults(tmp_path):
    y = YoutubeDownloader("u", str(tmp_path))
    assert (y.quality, y.media, y.format, y.resolution, y.codec, y.medias_list) == (
        "highest", "video", "mp4", "best", "best", []
    )


@pytest.mark.parametrize(
    "res,codec,expected",
    [
        ("best", "best", "bestvideo+bestaudio/best"),
        ("720", "best", "bestvideo[height<=720]+bestaudio/best"),
        ("best", "vp9", "bestvideo[vcodec^=vp9]+bestaudio/best"),
        ("1080", "avc", "bestvideo[height<=1080][vcodec^=avc]+bestaudio/best"),
        ("2160", "av01", "bestvideo[height<=2160][vcodec^=av01]+bestaudio/best"),
    ],
)
def test_get_yt_dlp_format(tmp_path, res, codec, expected):
    assert YoutubeDownloader("u", str(tmp_path), resolution=res, codec=codec).get_yt_dlp_format() == expected


def test_get_yt_dlp_format_without_attributes(tmp_path):
    y = YoutubeDownloader("u", str(tmp_path))
    del y.resolution
    del y.codec
    assert y.get_yt_dlp_format() == "bestvideo+bestaudio/best"


@pytest.mark.parametrize(
    "url,method",
    [
        ("https://www.youtube.com/playlist?list=PL1", "download_playlist"),
        ("https://www.youtube.com/watch?v=1", "download_video"),
        ("https://youtu.be/1", "download_video"),
    ],
)
def test_download_dispatch(tmp_path, mocker, url, method):
    y = YoutubeDownloader(url, str(tmp_path))
    pl = mocker.patch.object(y, "download_playlist")
    vid = mocker.patch.object(y, "download_video")
    y.download()
    (pl if method == "download_playlist" else vid).assert_called_once_with()
    (vid if method == "download_playlist" else pl).assert_not_called()


class TestDownloadVideo:
    def test_same_format_no_conversion(self, tmp_path, ydl_factory, classic, logs):
        target = str(tmp_path / "Title_20260101-000000.mp4")
        instances = ydl_factory({"id": "v"}, {"v": target})
        y = YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mp4", resolution="720")
        y.download_video()
        opts = instances[0].opts
        assert opts["format"] == "bestvideo[height<=720]+bestaudio/best"
        assert opts["outtmpl"].startswith(os.path.join(str(tmp_path), "%(title)s_"))
        assert opts["outtmpl"].endswith(".%(ext)s")
        assert instances[0].extracted == ("https://youtu.be/v", True)
        classic.assert_not_called()
        assert y.final_file_name == target
        assert has_log(logs(), "INFO", "Downloaded")

    def test_other_format_is_converted(self, tmp_path, ydl_factory, classic):
        target = tmp_path / "Title.webm"
        target.write_bytes(b"x")
        ydl_factory({"id": "v"}, {"v": str(target)})
        y = YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mp3")
        y.download_video()
        classic.assert_called_once_with(str(target), "mp3")
        assert not target.exists()
        assert y.final_file_name == "/out/converted.mp3"

    def test_tiktok_is_always_converted(self, tmp_path, ydl_factory, classic):
        ydl_factory({"id": "v"}, {"v": str(tmp_path / "t.mp4")})
        y = YoutubeDownloader("https://www.tiktok.com/@a/video/1", str(tmp_path), format="mp4")
        y.download_video()
        classic.assert_called_once()

    def test_conversion_failure_is_logged(self, tmp_path, ydl_factory, classic, logs):
        classic.return_value.convert.return_value = False
        ydl_factory({"id": "v"}, {"v": str(tmp_path / "t.webm")})
        YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mp3").download_video()
        assert has_log(logs(), "ERROR", "Error converting file")

    @known_bug("'.replace(\"webm\", ext)' also rewrites a title containing 'webm' (youtube_downloader.py:86)")
    def test_title_containing_webm_is_preserved(self, tmp_path, ydl_factory, classic):
        target = str(tmp_path / "my webm tutorial.mkv")
        ydl_factory({"id": "v"}, {"v": target})
        y = YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mkv")
        y.download_video()
        assert y.final_file_name == target


class TestDownloadPlaylist:
    def test_playlist_is_zipped(self, tmp_path, ydl_factory, classic, mocker):
        fm = mocker.patch.object(ytmod, "FileManager")
        fm.return_value.zip_final_filename = "/out/My_List.zip"
        info = {"title": "My/List", "entries": [{"id": "1", "title": "one"}, {"id": "2", "title": "two"}]}
        files = {"1": str(tmp_path / "pl" / "one.mp4"), "2": str(tmp_path / "pl" / "two.mp4")}
        instances = ydl_factory(info, files)
        y = YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp4")
        y.download_playlist()
        assert "%(playlist)s_" in instances[0].opts["outtmpl"]
        assert y.medias_list == [files["1"], files["2"]]
        fm.assert_called_once_with(y.medias_list, str(tmp_path), "My_List")
        fm.return_value.make_archive.assert_called_once_with()
        assert y.final_file_name == "/out/My_List.zip"
        classic.assert_not_called()

    def test_playlist_entries_are_converted(self, tmp_path, ydl_factory, classic, mocker):
        mocker.patch.object(ytmod, "FileManager")
        info = {"title": "L", "entries": [{"id": "1", "title": "one"}]}
        ydl_factory(info, {"1": str(tmp_path / "one.webm")})
        y = YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp3")
        y.download_playlist()
        assert y.medias_list == ["/out/converted.mp3"]

    def test_empty_playlist_dir_is_removed(self, tmp_path, ydl_factory, mocker, monkeypatch):
        mocker.patch.object(ytmod, "FileManager")
        monkeypatch.setattr(ytmod.time, "strftime", lambda fmt: "STAMP")
        (tmp_path / "L_STAMP").mkdir()
        ydl_factory({"title": "L", "entries": []}, {})
        YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path)).download_playlist()
        assert not (tmp_path / "L_STAMP").exists()
