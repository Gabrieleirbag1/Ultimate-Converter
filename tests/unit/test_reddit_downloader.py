"""Tests for reddit_downloader.RedditDownloader (HTTP mocked with requests-mock)."""
import os
import zipfile

import pytest
import requests

import reddit_downloader as rmod
from reddit_downloader import FILE, REDDIT_HEADERS, STREAM, RedditDownloader

API = "https://www.reddit.com/comments/{}.json?limit=1&raw_json=1"
OAUTH = "https://oauth.reddit.com/comments/{}?limit=1&raw_json=1"
BLOCKED = "<html><body>You've been blocked by network security.</body></html>"


@pytest.fixture(autouse=True)
def no_credentials(monkeypatch, tmp_path):
    """Anonymous by default, with an empty token cache."""
    monkeypatch.setattr(rmod, "REDDIT_COOKIES_FILE", str(tmp_path / "no-cookies.txt"))
    monkeypatch.setattr(rmod, "REDDIT_CLIENT_ID", None)
    monkeypatch.setattr(rmod, "REDDIT_CLIENT_SECRET", None)
    monkeypatch.setattr(rmod, "_token", {"value": None, "expires": 0.0})


@pytest.fixture
def credentials(monkeypatch, requests_mock):
    monkeypatch.setattr(rmod, "REDDIT_CLIENT_ID", "cid")
    monkeypatch.setattr(rmod, "REDDIT_CLIENT_SECRET", "csecret")
    return requests_mock.post(rmod.TOKEN_URL, json={"access_token": "tok", "expires_in": 86400})


COOKIES_TXT = (
    "# Netscape HTTP Cookie File\n"
    ".reddit.com\tTRUE\t/\tTRUE\t2000000000\treddit_session\tsess123\n"
    ".reddit.com\tTRUE\t/\tFALSE\t2000000000\tloid\tloid456\n"
)


@pytest.fixture
def cookies_file(monkeypatch, tmp_path):
    path = tmp_path / "reddit-cookies.txt"
    path.write_text(COOKIES_TXT)
    monkeypatch.setattr(rmod, "REDDIT_COOKIES_FILE", str(path))
    return path


@pytest.fixture
def rd(tmp_path):
    return RedditDownloader("https://www.reddit.com/r/pics/comments/abc/title/", str(tmp_path), format="mp4")


def _post_json(data):
    return [{"data": {"children": [{"data": data}]}}]


def test_user_agent_header():
    assert "Ultimate Converter" in REDDIT_HEADERS["User-Agent"]


def test_default_format(tmp_path):
    assert RedditDownloader("u", str(tmp_path)).format == "mp4"


# --------------------------------------------------------------------------- #
# resolve_medias
# --------------------------------------------------------------------------- #
class TestResolveMedias:
    def test_v_redd_it_uses_hls_playlist(self, rd):
        assert rd.resolve_medias("https://v.redd.it/xyz123") == [("https://v.redd.it/xyz123/HLSPlaylist.m3u8", STREAM)]
        assert rd.title == "xyz123"

    def test_v_redd_it_video_only_file_uses_playlist(self, rd):
        assert rd.resolve_medias("https://v.redd.it/xyz/DASH_720.mp4") == [("https://v.redd.it/xyz/HLSPlaylist.m3u8", STREAM)]

    def test_v_redd_it_playlist_is_kept(self, rd):
        url = "https://v.redd.it/xyz/DASHPlaylist.mpd?a=1"
        assert rd.resolve_medias(url) == [(url, STREAM)]

    def test_i_redd_it_is_passthrough(self, rd):
        url = "https://i.redd.it/abc.jpg"
        assert rd.resolve_medias(url) == [(url, FILE)]

    def test_preview_gif_is_rewritten_to_mp4(self, rd):
        url = "https://preview.redd.it/abc.gif?width=640&s=sig"
        assert rd.resolve_medias(url) == [("https://preview.redd.it/abc.gif?format=mp4", FILE)]

    def test_preview_gif_already_mp4_is_kept(self, rd):
        url = "https://preview.redd.it/abc.gif?format=mp4&s=sig"
        assert rd.resolve_medias(url) == [(url, FILE)]

    def test_preview_jpg_is_kept(self, rd):
        url = "https://external-preview.redd.it/abc.jpg?width=640"
        assert rd.resolve_medias(url) == [(url, FILE)]

    def test_media_wrapper_is_unwrapped(self, rd):
        url = "https://www.reddit.com/media?url=https%3A%2F%2Fi.redd.it%2Fabc.png"
        assert rd.resolve_medias(url) == [("https://i.redd.it/abc.png", FILE)]

    def test_media_wrapper_to_preview_gif(self, rd):
        url = "https://www.reddit.com/media?url=https%3A%2F%2Fpreview.redd.it%2Fz.gif%3Fwidth%3D1"
        assert rd.resolve_medias(url) == [("https://preview.redd.it/z.gif?format=mp4", FILE)]

    @pytest.mark.parametrize("url", ["https://www.reddit.com/media?foo=bar", "https://www.reddit.com/r/pics/"])
    def test_unsupported_url_raises(self, rd, url):
        with pytest.raises(ValueError, match="Unsupported Reddit URL"):
            rd.resolve_medias(url)

    @pytest.mark.parametrize("url", [
        "https://www.reddit.com/r/pics/comments/abc/title/",
        "https://old.reddit.com/r/pics/comments/abc/",
        "https://reddit.com/comments/abc",
        "https://www.reddit.com/user/someone/comments/abc/t/",
        "https://www.reddit.com/gallery/abc",
        "https://redd.it/abc",
        "www.reddit.com/r/pics/comments/abc/title/",
    ])
    def test_post_urls_use_the_api(self, rd, requests_mock, url):
        requests_mock.get(API.format("abc"), json=_post_json({"title": "T", "url": "https://i.redd.it/p.png"}))
        assert rd.resolve_medias(url) == [("https://i.redd.it/p.png", FILE)]
        assert requests_mock.last_request.headers["User-Agent"] == REDDIT_HEADERS["User-Agent"]
        assert rd.title == "T"

    def test_comment_url_uses_parent_post(self, rd, requests_mock, mocker):
        spy = mocker.spy(rd, "_extract_media_from_post")
        requests_mock.get(API.format("abc"), json=_post_json({"url": "https://i.redd.it/p.png"}))
        rd.resolve_medias("https://www.reddit.com/r/pics/comments/abc/title/comment/def456/")
        spy.assert_called_once_with("abc")

    def test_share_link_is_resolved_then_followed(self, rd, requests_mock):
        share = "https://www.reddit.com/r/pics/s/AbCdEf"
        requests_mock.head(share, status_code=307, headers={"Location": "https://www.reddit.com/r/pics/comments/zz9/t/"})
        requests_mock.head("https://www.reddit.com/r/pics/comments/zz9/t/", status_code=403)
        requests_mock.get(API.format("zz9"), json=_post_json({"url": "https://i.redd.it/final.jpg"}))
        assert rd.resolve_medias(share) == [("https://i.redd.it/final.jpg", FILE)]

    def test_share_link_without_redirect_raises(self, rd, requests_mock):
        share = "https://www.reddit.com/r/pics/s/AbCdEf"
        requests_mock.head(share, status_code=200)
        with pytest.raises(ValueError, match="Could not resolve Reddit share URL"):
            rd.resolve_medias(share)


def test_resolve_share_error(rd, requests_mock):
    requests_mock.head("https://www.reddit.com/r/a/s/b", exc=requests.Timeout("slow"))
    with pytest.raises(ValueError, match="Could not resolve Reddit share URL"):
        rd._resolve_reddit_share("https://www.reddit.com/r/a/s/b")


# --------------------------------------------------------------------------- #
# _fetch_post: public JSON API or OAuth
# --------------------------------------------------------------------------- #
class TestFetchPost:
    def test_public_api_without_credentials(self, rd, requests_mock):
        requests_mock.get(API.format("p1"), json=_post_json({"title": "x"}))
        assert rd._fetch_post("p1") == {"title": "x"}
        assert "Authorization" not in requests_mock.last_request.headers

    def test_blocked_ip_explains_how_to_configure_credentials(self, rd, requests_mock):
        requests_mock.get(API.format("p1"), status_code=403, text=BLOCKED)
        with pytest.raises(ValueError, match="src/secrets/reddit.secret"):
            rd._fetch_post("p1")

    @pytest.mark.parametrize("status", [403, 404, 429, 500])
    def test_http_error_raises_value_error(self, rd, requests_mock, status):
        requests_mock.get(API.format("p1"), status_code=status, json={"error": status})
        with pytest.raises(ValueError, match="Reddit API request failed"):
            rd._fetch_post("p1")

    def test_connection_error_raises_value_error(self, rd, requests_mock):
        requests_mock.get(API.format("p1"), exc=requests.ConnectionError("down"))
        with pytest.raises(ValueError, match="down"):
            rd._fetch_post("p1")

    @pytest.mark.parametrize("payload", [[], [{"data": {"children": []}}], [{"nope": 1}], {"kind": "x"}])
    def test_unexpected_structure(self, rd, requests_mock, payload):
        requests_mock.get(API.format("p1"), json=payload)
        with pytest.raises(ValueError, match="Unexpected Reddit API response"):
            rd._fetch_post("p1")

    def test_oauth_api_with_credentials(self, rd, requests_mock, credentials):
        requests_mock.get(OAUTH.format("p1"), json=_post_json({"title": "x"}))
        assert rd._fetch_post("p1") == {"title": "x"}
        assert requests_mock.last_request.headers["Authorization"] == "bearer tok"
        assert credentials.last_request.text == "grant_type=client_credentials"
        assert credentials.last_request.headers["Authorization"].startswith("Basic ")

    def test_token_is_cached(self, rd, requests_mock, credentials):
        requests_mock.get(OAUTH.format("p1"), json=_post_json({}))
        rd._fetch_post("p1")
        rd._fetch_post("p1")
        assert credentials.call_count == 1

    def test_expired_token_is_refreshed_once(self, rd, requests_mock, credentials):
        api = requests_mock.get(OAUTH.format("p1"), [{"status_code": 401}, {"json": _post_json({"title": "x"})}])
        assert rd._fetch_post("p1") == {"title": "x"}
        assert credentials.call_count == 2 and api.call_count == 2

    def test_account_cookies_are_sent(self, rd, requests_mock, cookies_file):
        requests_mock.get(API.format("p1"), json=_post_json({"title": "x"}))
        assert rd._fetch_post("p1") == {"title": "x"}
        cookie = requests_mock.last_request.headers["Cookie"]
        assert "reddit_session=sess123" in cookie and "loid=loid456" in cookie

    def test_blocked_even_with_cookies(self, rd, requests_mock, cookies_file):
        requests_mock.get(API.format("p1"), status_code=403, text=BLOCKED)
        with pytest.raises(ValueError, match="even with the account cookies"):
            rd._fetch_post("p1")

    def test_oauth_has_priority_over_cookies(self, rd, requests_mock, credentials, cookies_file):
        requests_mock.get(OAUTH.format("p1"), json=_post_json({}))
        rd._fetch_post("p1")
        assert "Cookie" not in requests_mock.last_request.headers

    def test_invalid_credentials(self, rd, requests_mock, credentials):
        requests_mock.post(rmod.TOKEN_URL, status_code=401)
        with pytest.raises(ValueError, match="Could not get a Reddit OAuth token"):
            rd._fetch_post("p1")


# --------------------------------------------------------------------------- #
# Media of a post
# --------------------------------------------------------------------------- #
class TestPostMedias:
    def medias(self, data):
        return RedditDownloader._medias_from_post_data(RedditDownloader("u", "/tmp"), data)

    def test_reddit_video_hls_has_priority(self):
        assert self.medias({
            "is_video": True, "url": "https://v.redd.it/v",
            "secure_media": {"reddit_video": {"hls_url": "H", "dash_url": "D"}},
            "preview": {"images": [{"variants": {"mp4": {"source": {"url": "M"}}}}]},
        }) == [("H", STREAM)]

    def test_reddit_video_dash(self):
        assert self.medias({"media": {"reddit_video": {"dash_url": "D"}}}) == [("D", STREAM)]

    def test_video_without_media_info(self):
        assert self.medias({"is_video": True, "url": "https://v.redd.it/v"}) == [
            ("https://v.redd.it/v/HLSPlaylist.m3u8", STREAM)]

    def test_gallery_in_author_order(self):
        assert self.medias({
            "is_gallery": True, "url": "https://www.reddit.com/gallery/g",
            "gallery_data": {"items": [{"media_id": "b"}, {"media_id": "a"}, {"media_id": "c"}]},
            "media_metadata": {
                "a": {"status": "valid", "e": "Image", "s": {"u": "https://preview.redd.it/a.jpg?s=1"}},
                "b": {"status": "valid", "e": "AnimatedImage", "s": {"gif": "G", "mp4": "M"}},
                "c": {"status": "failed"},
            },
        }) == [("M", FILE), ("https://preview.redd.it/a.jpg?s=1", FILE)]

    def test_gif_hosted_as_video(self):
        assert self.medias({"preview": {"reddit_video_preview": {"hls_url": "H"}}, "url": "https://i.imgur.com/x.gifv"}) == [("H", STREAM)]

    def test_mp4_variant_before_gif(self):
        assert self.medias({"preview": {"images": [{"variants": {
            "gif": {"source": {"url": "G"}}, "mp4": {"source": {"url": "M"}}}}]}, "url": "U"}) == [("M", FILE)]

    def test_gif_variant(self):
        assert self.medias({"preview": {"images": [{"variants": {"gif": {"source": {"url": "G"}}}}]}}) == [("G", FILE)]

    @pytest.mark.parametrize("data", [
        {"url": "https://i.redd.it/p.png"},
        {"preview": {"images": []}, "url": "https://i.redd.it/p.png"},
        {"preview": {"images": [{"variants": {}}]}, "url": "https://i.redd.it/p.png"},
        {"url": "https://www.reddit.com/r/x/", "url_overridden_by_dest": "https://i.redd.it/p.png"},
    ])
    def test_image_post(self, data):
        assert self.medias(data) == [("https://i.redd.it/p.png", FILE)]

    def test_external_image(self):
        assert self.medias({"url": "https://i.imgur.com/x.JPG"}) == [("https://i.imgur.com/x.JPG", FILE)]

    def test_external_video_site_goes_to_yt_dlp(self):
        assert self.medias({"url": "https://youtu.be/abc"}) == [("https://youtu.be/abc", STREAM)]

    @pytest.mark.parametrize("data", [{"title": "text"}, {"url": "https://www.reddit.com/r/x/comments/p1/t/"}])
    def test_text_post_has_no_media(self, data):
        assert self.medias(data) == []


class TestExtractMedia:
    def test_crosspost_uses_original_post(self, rd, requests_mock):
        requests_mock.get(API.format("p1"), json=_post_json({
            "title": "Crosspost", "url": "https://www.reddit.com/r/a/comments/p0/t/",
            "crosspost_parent_list": [{"is_video": True, "url": "https://v.redd.it/v",
                                       "secure_media": {"reddit_video": {"hls_url": "H"}}}],
        }))
        assert rd._extract_media_from_post("p1") == [("H", STREAM)]
        assert rd.title == "Crosspost"

    def test_no_media_raises(self, rd, requests_mock):
        requests_mock.get(API.format("p1"), json=_post_json({"title": "text post"}))
        with pytest.raises(ValueError, match="No downloadable media"):
            rd._extract_media_from_post("p1")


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
        ("https://i.redd.it/a.webp", "webp"),
        ("https://preview.redd.it/a.jpg?width=640&s=x", "jpg"),
        ("https://i.imgur.com/a.PNG", "png"),
        ("https://v.redd.it/abc", "mp4"),  # falls back to requested format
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
    assert rd.medias_list == []
    conv.assert_called_once_with("png")


def test_download_end_to_end_gif_preview_as_mp4(tmp_path, requests_mock, mocker):
    conv = mocker.patch.object(rmod.RedditDownloader, "convert_file")
    requests_mock.get("https://preview.redd.it/funny.gif?format=mp4", content=b"MP4")
    rd = RedditDownloader("https://preview.redd.it/funny.gif?width=1&s=x", str(tmp_path), format="mp4")
    rd.download()
    assert rd.final_file_name.endswith(".mp4")
    conv.assert_called_once_with("mp4")


def test_download_post_is_named_after_its_title(tmp_path, requests_mock, mocker):
    mocker.patch.object(rmod.RedditDownloader, "convert_file")
    requests_mock.get(API.format("p1"), json=_post_json({"title": "My cat: the best?", "url": "https://i.redd.it/x.jpg"}))
    requests_mock.get("https://i.redd.it/x.jpg", content=b"JPG")
    rd = RedditDownloader("https://www.reddit.com/r/cats/comments/p1/t/", str(tmp_path), format="jpg")
    rd.download()
    assert rd.final_file_name == os.path.join(str(tmp_path), "My cat_ the best_.jpg")


def test_download_gallery_is_zipped(tmp_path, requests_mock, mocker):
    mocker.patch.object(rmod.RedditDownloader, "convert_file")
    requests_mock.get(API.format("g1"), json=_post_json({
        "title": "Gallery", "is_gallery": True,
        "gallery_data": {"items": [{"media_id": "a"}, {"media_id": "b"}]},
        "media_metadata": {"a": {"s": {"u": "https://preview.redd.it/a.jpg?s=1"}},
                           "b": {"s": {"u": "https://preview.redd.it/b.png?s=2"}}},
    }))
    requests_mock.get("https://preview.redd.it/a.jpg?s=1", content=b"A")
    requests_mock.get("https://preview.redd.it/b.png?s=2", content=b"B")
    rd = RedditDownloader("https://www.reddit.com/gallery/g1", str(tmp_path), format="jpg")
    rd.download()
    assert rd.final_file_name.endswith(".zip")
    with zipfile.ZipFile(rd.final_file_name) as z:
        assert sorted(z.namelist()) == ["Gallery_1.jpg", "Gallery_2.png"]


def test_download_video_post_with_yt_dlp(tmp_path, requests_mock, mocker):
    requests_mock.get(API.format("v1"), json=_post_json({
        "title": "Funny video", "is_video": True, "url": "https://v.redd.it/vid",
        "secure_media": {"reddit_video": {"hls_url": "https://v.redd.it/vid/HLSPlaylist.m3u8?a=1"}},
    }))
    downloaded = tmp_path / "HLSPlaylist.mp4"

    def fake_download(self):
        downloaded.write_bytes(b"MP4")
        self.final_file_name = str(downloaded)

    yt = mocker.patch("youtube_downloader.YoutubeDownloader.download_video", autospec=True, side_effect=fake_download)
    rd = RedditDownloader("https://www.reddit.com/r/x/comments/v1/t/", str(tmp_path), format="mp4")
    rd.download()
    assert yt.call_args.args[0].url == "https://v.redd.it/vid/HLSPlaylist.m3u8?a=1"
    assert rd.final_file_name == os.path.join(str(tmp_path), "Funny video.mp4")
    assert (tmp_path / "Funny video.mp4").read_bytes() == b"MP4"
    assert not downloaded.exists()


def test_download_without_media_raises(tmp_path, requests_mock):
    requests_mock.get(API.format("p1"), json=_post_json({"title": "text post"}))
    rd = RedditDownloader("https://www.reddit.com/r/x/comments/p1/t/", str(tmp_path))
    with pytest.raises(ValueError, match="No downloadable media"):
        rd.download()


# --------------------------------------------------------------------------- #
# load_cookies
# --------------------------------------------------------------------------- #
def test_load_cookies_without_file():
    assert rmod.load_cookies() is None


def test_load_cookies(cookies_file):
    assert {c.name: c.value for c in rmod.load_cookies()} == {"reddit_session": "sess123", "loid": "loid456"}


def test_load_cookies_invalid_file(cookies_file, mocker):
    log = mocker.patch.object(rmod, "log")
    cookies_file.write_text("not a cookies file")
    assert rmod.load_cookies() is None
    assert log.call_args.args[1] == "WARNING"


def test_load_cookies_warns_when_logged_out(cookies_file, mocker):
    log = mocker.patch.object(rmod, "log")
    cookies_file.write_text(COOKIES_TXT.splitlines()[0] + "\n" + COOKIES_TXT.splitlines()[2] + "\n")
    assert len(rmod.load_cookies()) == 1
    assert "reddit_session" in log.call_args.args[0]
