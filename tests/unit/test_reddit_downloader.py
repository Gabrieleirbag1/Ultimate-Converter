"""Tests for reddit_downloader.RedditDownloader (HTTP mocked with requests-mock)."""
import os

import pytest
import requests

import reddit_downloader as rmod
from reddit_downloader import REDDIT_HEADERS, RedditDownloader


@pytest.fixture
def rd(tmp_path):
    return RedditDownloader("https://www.reddit.com/r/pics/comments/abc/title/", str(tmp_path), format="mp4")


def _post_json(data):
    return [{"data": {"children": [{"data": data}]}}]


API = "https://www.reddit.com/comments/{}.json?limit=1&raw_json=1"


def test_user_agent_header():
    assert "Ultimate Converter" in REDDIT_HEADERS["User-Agent"]


def test_default_format(tmp_path):
    assert RedditDownloader("u", str(tmp_path)).format == "mp4"


# --------------------------------------------------------------------------- #
# normalize_url
# --------------------------------------------------------------------------- #
class TestNormalizeUrl:
    def test_v_redd_it_delegates_to_youtube(self, rd, mocker):
        yt = mocker.patch("youtube_downloader.YoutubeDownloader")
        url = "https://v.redd.it/xyz123"
        assert rd.normalize_url(url) == url
        yt.assert_called_once_with(url, rd.output_path, format="mp4")
        yt.return_value.download_video.assert_called_once_with()

    def test_i_redd_it_is_passthrough(self, rd):
        url = "https://i.redd.it/abc.jpg"
        assert rd.normalize_url(url) == url

    def test_preview_gif_is_rewritten_to_mp4(self, rd):
        url = "https://preview.redd.it/abc.gif?width=640&s=sig"
        assert rd.normalize_url(url) == "https://preview.redd.it/abc.gif?format=mp4"

    def test_preview_gif_already_mp4_is_kept(self, rd):
        url = "https://preview.redd.it/abc.gif?format=mp4&s=sig"
        assert rd.normalize_url(url) == url

    def test_preview_jpg_is_kept(self, rd):
        url = "https://preview.redd.it/abc.jpg?width=640"
        assert rd.normalize_url(url) == url

    def test_media_wrapper_is_unwrapped(self, rd):
        url = "https://www.reddit.com/media?url=https%3A%2F%2Fi.redd.it%2Fabc.png"
        assert rd.normalize_url(url) == "https://i.redd.it/abc.png"

    def test_media_wrapper_to_preview_gif(self, rd):
        url = "https://www.reddit.com/media?url=https%3A%2F%2Fpreview.redd.it%2Fz.gif%3Fwidth%3D1"
        assert rd.normalize_url(url) == "https://preview.redd.it/z.gif?format=mp4"

    def test_media_without_url_param_falls_back(self, rd):
        url = "https://www.reddit.com/media?foo=bar"
        assert rd.normalize_url(url) == url

    def test_unknown_url_is_unquoted(self, rd):
        assert rd.normalize_url("https://example.com/a%20b.png") == "https://example.com/a b.png"

    def test_post_url_uses_json_api(self, rd, requests_mock):
        requests_mock.get(API.format("abc"), json=_post_json({"url": "https://i.redd.it/p.png"}))
        assert rd.normalize_url("https://www.reddit.com/r/pics/comments/abc/title/") == "https://i.redd.it/p.png"
        assert requests_mock.last_request.headers["User-Agent"] == REDDIT_HEADERS["User-Agent"]

    def test_comment_url_uses_parent_post(self, rd, requests_mock, mocker):
        spy = mocker.spy(rd, "_extract_media_from_post")
        requests_mock.get(API.format("abc"), json=_post_json({"url": "https://i.redd.it/p.png"}))
        rd.normalize_url("https://www.reddit.com/r/pics/comments/abc/title/comment/def456/")
        spy.assert_called_once_with("abc", "def456")

    def test_share_link_is_resolved_then_followed(self, rd, requests_mock):
        share = "https://www.reddit.com/r/pics/s/AbCdEf"
        requests_mock.head(share, status_code=301, headers={"Location": "https://www.reddit.com/r/pics/comments/zz9/t/"})
        requests_mock.head("https://www.reddit.com/r/pics/comments/zz9/t/", status_code=200)
        requests_mock.get(API.format("zz9"), json=_post_json({"url": "https://i.redd.it/final.jpg"}))
        assert rd.normalize_url(share) == "https://i.redd.it/final.jpg"

    def test_post_with_video_routes_to_youtube(self, rd, requests_mock, mocker):
        yt = mocker.patch("youtube_downloader.YoutubeDownloader")
        requests_mock.get(API.format("abc"), json=_post_json({"is_video": True, "url": "https://v.redd.it/vid"}))
        assert rd.normalize_url("https://www.reddit.com/r/x/comments/abc/") == "https://v.redd.it/vid"
        yt.assert_called_once()


# --------------------------------------------------------------------------- #
# _extract_media_from_post
# --------------------------------------------------------------------------- #
class TestExtractMedia:
    def _mock(self, requests_mock, data):
        requests_mock.get(API.format("p1"), json=_post_json(data))

    def test_video_has_priority(self, rd, requests_mock):
        self._mock(requests_mock, {
            "is_video": True, "url": "https://v.redd.it/v",
            "preview": {"images": [{"variants": {"mp4": {"source": {"url": "M"}}}}]},
        })
        assert rd._extract_media_from_post("p1") == "https://v.redd.it/v"

    def test_mp4_variant_before_gif(self, rd, requests_mock):
        self._mock(requests_mock, {"preview": {"images": [{"variants": {
            "gif": {"source": {"url": "G"}}, "mp4": {"source": {"url": "M"}}}}]}, "url": "U"})
        assert rd._extract_media_from_post("p1") == "M"

    def test_gif_variant(self, rd, requests_mock):
        self._mock(requests_mock, {"preview": {"images": [{"variants": {"gif": {"source": {"url": "G"}}}}]}, "url": "U"})
        assert rd._extract_media_from_post("p1") == "G"

    def test_falls_back_to_post_url(self, rd, requests_mock):
        self._mock(requests_mock, {"preview": {"images": [{"variants": {}}]}, "url": "U"})
        assert rd._extract_media_from_post("p1") == "U"

    def test_no_preview_key(self, rd, requests_mock):
        self._mock(requests_mock, {"url": "U"})
        assert rd._extract_media_from_post("p1") == "U"

    def test_empty_images_list(self, rd, requests_mock):
        self._mock(requests_mock, {"preview": {"images": []}, "url": "U"})
        assert rd._extract_media_from_post("p1") == "U"

    def test_no_media_raises(self, rd, requests_mock):
        self._mock(requests_mock, {"title": "text post"})
        with pytest.raises(ValueError, match="No downloadable media"):
            rd._extract_media_from_post("p1")

    @pytest.mark.parametrize("status", [403, 404, 429, 500])
    def test_http_error_raises_value_error(self, rd, requests_mock, status):
        requests_mock.get(API.format("p1"), status_code=status)
        with pytest.raises(ValueError, match="Reddit API request failed"):
            rd._extract_media_from_post("p1")

    def test_connection_error_raises_value_error(self, rd, requests_mock):
        requests_mock.get(API.format("p1"), exc=requests.ConnectionError("down"))
        with pytest.raises(ValueError, match="down"):
            rd._extract_media_from_post("p1")

    @pytest.mark.parametrize("payload", [[], [{"data": {"children": []}}], [{"nope": 1}]])
    def test_unexpected_structure(self, rd, requests_mock, payload):
        requests_mock.get(API.format("p1"), json=payload)
        with pytest.raises(ValueError, match="Unexpected Reddit API response"):
            rd._extract_media_from_post("p1")


def test_resolve_share_error(rd, requests_mock):
    requests_mock.head("https://www.reddit.com/r/a/s/b", exc=requests.Timeout("slow"))
    with pytest.raises(ValueError, match="Could not resolve Reddit share URL"):
        rd._resolve_reddit_share("https://www.reddit.com/r/a/s/b")


# --------------------------------------------------------------------------- #
# get_extension / _ensure_mp4
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://preview.redd.it/a.gif?format=mp4", "mp4"),
        ("https://i.redd.it/a.gif", "gif"),
        ("https://i.redd.it/a.jpg", "jpg"),
        ("https://i.redd.it/a.jpeg", "jpg"),
        ("https://i.redd.it/a.png", "png"),
        ("https://i.redd.it/a.webp", "mp4"),  # falls back to requested format
        ("https://v.redd.it/abc", "mp4"),
    ],
)
def test_get_extension(rd, url, expected):
    assert rd.get_extension(url) == expected


def test_get_extension_falls_back_to_requested_format(tmp_path):
    assert RedditDownloader("u", str(tmp_path), format="webm").get_extension("https://x/y") == "webm"


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://preview.redd.it/a.gif", "https://preview.redd.it/a.gif?format=mp4"),
        ("https://preview.redd.it/a.gif?s=1", "https://preview.redd.it/a.gif?format=mp4"),
        ("https://preview.redd.it/a.gif?format=mp4", "https://preview.redd.it/a.gif?format=mp4"),
        ("https://preview.redd.it/a.png?s=1", "https://preview.redd.it/a.png?s=1"),
    ],
)
def test_ensure_mp4(rd, url, expected):
    assert rd._ensure_mp4(url) == expected


# --------------------------------------------------------------------------- #
# download_file / download
# --------------------------------------------------------------------------- #
def test_download_file_writes_content(rd, requests_mock, tmp_path):
    body = b"\x89PNG" + b"0" * 5000
    requests_mock.get("https://i.redd.it/a.png", content=body, headers={"content-length": str(len(body))})
    out = tmp_path / "a.png"
    rd.download_file("https://i.redd.it/a.png", str(out))
    assert out.read_bytes() == body


def test_download_file_without_content_length(rd, requests_mock, tmp_path):
    requests_mock.get("https://i.redd.it/a.png", content=b"abc")
    out = tmp_path / "a.png"
    rd.download_file("https://i.redd.it/a.png", str(out))
    assert out.read_bytes() == b"abc"


def test_download_file_http_error(rd, requests_mock, tmp_path):
    requests_mock.get("https://i.redd.it/a.png", status_code=404)
    with pytest.raises(requests.HTTPError):
        rd.download_file("https://i.redd.it/a.png", str(tmp_path / "a.png"))
    assert not (tmp_path / "a.png").exists()


def test_download_end_to_end_image(tmp_path, requests_mock, mocker):
    conv = mocker.patch.object(rmod.RedditDownloader, "convert_file")
    requests_mock.get("https://i.redd.it/cat.png", content=b"PNGDATA")
    rd = RedditDownloader("https://i.redd.it/cat.png", str(tmp_path), format="png")
    rd.download()
    assert rd.final_file_name == os.path.join(str(tmp_path), "cat.png")
    assert (tmp_path / "cat.png").read_bytes() == b"PNGDATA"
    conv.assert_called_once_with("png")


def test_download_end_to_end_gif_preview_as_mp4(tmp_path, requests_mock, mocker):
    conv = mocker.patch.object(rmod.RedditDownloader, "convert_file")
    requests_mock.get("https://preview.redd.it/funny.gif?format=mp4", content=b"MP4")
    rd = RedditDownloader("https://preview.redd.it/funny.gif?width=1&s=x", str(tmp_path), format="mp4")
    rd.download()
    assert rd.final_file_name.endswith(".mp4")
    conv.assert_called_once_with("mp4")
