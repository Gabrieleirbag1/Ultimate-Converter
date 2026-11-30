"""Tests for instagram_downloader.InstagramDownloader (instaloader mocked)."""
import os
from datetime import datetime
from unittest.mock import MagicMock

import pytest

import instagram_downloader as imod
from instagram_downloader import InstagramDownloader
from tests.helpers import has_log


@pytest.fixture
def loader(mocker):
    return mocker.patch.object(imod, "Instaloader")


@pytest.fixture
def post_cls(mocker):
    return mocker.patch.object(imod, "Post")


def _post(is_video, shortcode="ABC123"):
    p = MagicMock()
    p.is_video = is_video
    p.shortcode = shortcode
    p.video_url = "https://cdn.insta/video.mp4"
    p.url = "https://cdn.insta/image.jpg"
    p.date_utc = datetime(2025, 1, 1)
    return p


def test_session_is_loaded_from_secrets(loader, tmp_path, monkeypatch):
    monkeypatch.setattr(imod, "INSTAGRAM_USERNAME", "bob")
    monkeypatch.setattr(imod, "INSTAGRAM_FILENAME", "/secrets/instaloader-session")
    InstagramDownloader("https://instagram.com/p/X/", str(tmp_path))
    loader.return_value.load_session_from_file.assert_called_once_with("bob", "/secrets/instaloader-session")


def test_session_filename_none(loader, tmp_path, monkeypatch):
    monkeypatch.setattr(imod, "INSTAGRAM_FILENAME", None)
    InstagramDownloader("https://instagram.com/p/X/", str(tmp_path))
    assert loader.return_value.load_session_from_file.call_args.args[1] is None


def test_default_format(loader, tmp_path):
    assert InstagramDownloader("u/", str(tmp_path)).format == "mp4"


@pytest.mark.parametrize(
    "url,shortcode",
    [
        ("https://www.instagram.com/p/ABC123/", "ABC123"),
        ("https://www.instagram.com/reel/XyZ_-9/", "XyZ_-9"),
        ("https://www.instagram.com/tv/TV1/", "TV1"),
    ],
)
def test_shortcode_is_extracted(loader, post_cls, tmp_path, mocker, url, shortcode):
    post_cls.from_shortcode.return_value = _post(False)
    d = InstagramDownloader(url, str(tmp_path), format="jpg")
    mocker.patch.object(d, "download_image")
    d.download()
    post_cls.from_shortcode.assert_called_once_with(loader.return_value.context, shortcode)


def test_video_post_routes_to_download_video(loader, post_cls, tmp_path, mocker):
    post = _post(True)
    post_cls.from_shortcode.return_value = post
    d = InstagramDownloader("https://instagram.com/reel/A/", str(tmp_path))
    v = mocker.patch.object(d, "download_video")
    i = mocker.patch.object(d, "download_image")
    d.download()
    v.assert_called_once_with(post)
    i.assert_not_called()


def test_image_post_routes_to_download_image(loader, post_cls, tmp_path, mocker):
    post = _post(False)
    post_cls.from_shortcode.return_value = post
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path))
    v = mocker.patch.object(d, "download_video")
    i = mocker.patch.object(d, "download_image")
    d.download()
    i.assert_called_once_with(post)
    v.assert_not_called()


@pytest.mark.parametrize("fmt,ext,warned", [("mp4", "mp4", False), ("webm", "webm", False), ("mp3", "mp4", True), ("gif", "mp4", True)])
def test_download_video_extension(loader, tmp_path, mocker, logs, fmt, ext, warned):
    d = InstagramDownloader("https://instagram.com/reel/A/", str(tmp_path), format=fmt)
    dl = mocker.patch.object(d, "download_file")
    post = _post(True)
    d.download_video(post)
    dl.assert_called_once_with(post.video_url, post, ext)
    assert has_log(logs(), "WARNING", "not supported for videos") is warned


@pytest.mark.parametrize("fmt,ext,warned", [("jpg", "jpg", False), ("png", "png", False), ("webp", "jpg", True), ("mp4", "jpg", True)])
def test_download_image_extension(loader, tmp_path, mocker, logs, fmt, ext, warned):
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path), format=fmt)
    dl = mocker.patch.object(d, "download_file")
    post = _post(False)
    d.download_image(post)
    dl.assert_called_once_with(post.url, post, ext)
    assert has_log(logs(), "WARNING", "not supported for images") is warned


def test_download_file_uses_shortcode_and_converts(loader, tmp_path, mocker):
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path), format="jpg")
    conv = mocker.patch.object(d, "convert_file")
    post = _post(False, shortcode="SC1")
    d.download_file("https://cdn/x.jpg", post, "jpg")
    assert d.final_file_name == os.path.join(str(tmp_path), "SC1.jpg")
    loader.return_value.download_pic.assert_called_once_with(
        os.path.join(str(tmp_path), "SC1"), "https://cdn/x.jpg", post.date_utc
    )
    conv.assert_called_once_with("jpg")
