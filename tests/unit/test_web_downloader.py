"""Tests for web.WebDownloader routing."""
import os

import pytest

import web
from tests.helpers import has_log

DOWNLOADERS = ("YoutubeDownloader", "RedditDownloader", "TwitterDownloader", "InstagramDownloader", "SpotifyDownloader")


@pytest.fixture
def mocks(mocker):
    out = {}
    for name in DOWNLOADERS:
        m = mocker.patch.object(web, name)
        m.return_value.final_file_name = f"/out/{name}.bin"
        m.return_value.medias_list = [f"{name}-1", f"{name}-2"]
        out[name] = m
    return out


def test_init_defaults(isolated_fs):
    w = web.WebDownloader("u", "mp4")
    assert (w.url, w.format, w.resolution, w.codec, w.medias_list) == ("u", "mp4", "best", "best", [])
    assert w.output_path == os.path.join(str(isolated_fs.root), "output")


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.youtube.com/watch?v=abc", "YoutubeDownloader"),
        ("https://youtu.be/abc", "YoutubeDownloader"),
        ("https://www.YOUTUBE.com/watch?v=abc", "YoutubeDownloader"),
        ("https://music.youtube.com/playlist?list=PL1", "YoutubeDownloader"),
        ("https://www.tiktok.com/@u/video/1", "YoutubeDownloader"),
        ("https://www.reddit.com/r/pics/comments/abc/x/", "RedditDownloader"),
        ("https://v.redd.it/abc", "RedditDownloader"),
        ("https://i.redd.it/abc.jpg", "RedditDownloader"),
        ("https://twitter.com/u/status/1", "TwitterDownloader"),
        ("https://x.com/u/status/1", "TwitterDownloader"),
        ("https://X.COM/u/status/1", "TwitterDownloader"),
        ("https://www.instagram.com/p/ABC/", "InstagramDownloader"),
        ("https://www.instagram.com/reel/ABC/", "InstagramDownloader"),
        ("https://open.spotify.com/track/1", "SpotifyDownloader"),
        ("https://open.spotify.com/intl-fr/album/1", "SpotifyDownloader"),
        ("https://soundcloud.com/artist/track", "YoutubeDownloader"),
        ("https://soundcloud.com/artist/sets/my-ep", "YoutubeDownloader"),
    ],
)
def test_routing(isolated_fs, mocks, url, expected):
    w = web.WebDownloader(url, "mp4")
    assert w.setup_download() is True
    for name, m in mocks.items():
        if name == expected:
            m.assert_called_once()
            m.return_value.download.assert_called_once_with()
        else:
            m.assert_not_called()
    assert w.filename == f"/out/{expected}.bin"
    assert w.medias_list == [f"{expected}-1", f"{expected}-2"]


def test_youtube_receives_resolution_and_codec(isolated_fs, mocks):
    w = web.WebDownloader("https://youtu.be/x", "mp4", resolution="720", codec="vp9")
    w.setup_download()
    mocks["YoutubeDownloader"].assert_called_once_with(
        "https://youtu.be/x", w.output_path, format="mp4", resolution="720", codec="vp9"
    )


@pytest.mark.parametrize(
    "url,name",
    [
        ("https://reddit.com/r/a/comments/b", "RedditDownloader"),
        ("https://x.com/a/status/1", "TwitterDownloader"),
        ("https://instagram.com/p/a/", "InstagramDownloader"),
        ("https://open.spotify.com/track/1", "SpotifyDownloader"),
    ],
)
def test_other_downloaders_get_format_only(isolated_fs, mocks, url, name):
    w = web.WebDownloader(url, "mp3", resolution="720", codec="vp9")
    w.setup_download()
    mocks[name].assert_called_once_with(url, w.output_path, format="mp3")


@pytest.mark.parametrize(
    "url", ["https://soundcloud.com/artist/track", "https://soundcloud.com/artist/sets/my-ep"]
)
def test_soundcloud_gets_format_only(isolated_fs, mocks, url):
    w = web.WebDownloader(url, "mp3", resolution="720", codec="vp9")
    assert w.setup_download() is True
    mocks["YoutubeDownloader"].assert_called_once_with(url, w.output_path, format="mp3")


@pytest.mark.parametrize("url", ["https://vimeo.com/1", "not a url", "", "https://example.org/video.mp4"])
def test_unknown_url_returns_none(isolated_fs, mocks, url):
    assert web.WebDownloader(url, "mp4").setup_download() is None
    for m in mocks.values():
        m.assert_not_called()


def test_downloader_exception_returns_none_and_logs_critical(isolated_fs, mocks, logs):
    mocks["YoutubeDownloader"].return_value.download.side_effect = RuntimeError("yt blocked")
    assert web.WebDownloader("https://youtu.be/x", "mp4").setup_download() is None
    assert has_log(logs(), "CRITICAL", "yt blocked")


def test_constructor_exception_returns_none(isolated_fs, mocks):
    mocks["InstagramDownloader"].side_effect = FileNotFoundError("no session")
    assert web.WebDownloader("https://instagram.com/p/a/", "jpg").setup_download() is None


@pytest.mark.parametrize(
    "url,expected",
    [
        ("youtube.com/watch?v=1", "YoutubeDownloader"),
        ("  https://youtu.be/1  ", "YoutubeDownloader"),
        ("https://m.youtube.com/watch?v=1", "YoutubeDownloader"),
        ("https://vm.tiktok.com/ZM1/", "YoutubeDownloader"),
        ("https://mobile.twitter.com/u/status/1", "TwitterDownloader"),
        ("https://spotify.link/abc", "SpotifyDownloader"),
        ("https://m.soundcloud.com/artist/track", "YoutubeDownloader"),
        ("https://on.soundcloud.com/AbC123", "YoutubeDownloader"),
        ("soundcloud.com/artist/track", "YoutubeDownloader"),
    ],
)
def test_routing_variants(isolated_fs, mocks, url, expected):
    assert web.WebDownloader(url, "mp4").setup_download() is True
    mocks[expected].assert_called_once()


@pytest.mark.parametrize(
    "url",
    ["https://notyoutube.com/watch", "https://evil.com/?u=youtube.com", "https://youtube.com.evil.io/x",
     "https://myinstagram.net/p/1", "http://[::1", "https://example.org/x.com/status/1",
     "https://notsoundcloud.com/a/t", "https://soundcloud.com.evil.io/a/t"],
)
def test_lookalike_hosts_are_rejected(isolated_fs, mocks, url):
    assert web.WebDownloader(url, "mp4").setup_download() is None
    for m in mocks.values():
        m.assert_not_called()


@pytest.mark.parametrize(
    "url,host",
    [("https://WWW.YouTube.com/x", "www.youtube.com"), ("youtu.be/x", "youtu.be"), ("", ""), ("http://[::1", "")],
)
def test_get_hostname(url, host):
    assert web.get_hostname(url) == host


def test_youtube_has_priority_over_other_keywords(isolated_fs, mocks):
    web.WebDownloader("https://youtube.com/watch?v=1&ref=reddit", "mp4").setup_download()
    mocks["YoutubeDownloader"].assert_called_once()
    mocks["RedditDownloader"].assert_not_called()


@pytest.mark.parametrize("url", ["https://www.netflix.com/watch/1", "https://app.box.com/s/abc"])
def test_domains_containing_x_com_are_not_twitter(isolated_fs, mocks, url):
    assert web.WebDownloader(url, "mp4").setup_download() is None
