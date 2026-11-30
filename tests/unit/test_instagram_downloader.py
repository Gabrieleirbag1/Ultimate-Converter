"""Tests for instagram_downloader.InstagramDownloader (instaloader / yt-dlp mocked)."""
import os
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from instaloader.exceptions import TooManyRequestsException

import instagram_downloader as imod
from instagram_downloader import FailFastRateController, InstagramDownloader
from tests.helpers import has_log


@pytest.fixture
def loader(mocker):
    return mocker.patch.object(imod, "Instaloader")


@pytest.fixture
def post_cls(mocker):
    return mocker.patch.object(imod, "Post")


def _post(is_video, shortcode="ABC123", typename=None):
    p = MagicMock()
    p.is_video = is_video
    p.typename = typename or ("GraphVideo" if is_video else "GraphImage")
    p.shortcode = shortcode
    p.video_url = "https://cdn.insta/video.mp4?x=1"
    p.url = "https://cdn.insta/image.jpg?x=1"
    p.date_utc = datetime(2025, 1, 1)
    return p


def _fake_download_pic(ext_by_url=None):
    """download_pic replacement writing ``<base>.<ext>`` like instaloader does."""

    def download_pic(base, url, mtime):
        ext = (ext_by_url or {}).get(url, url.split("?")[0].rsplit(".", 1)[1])
        with open(f"{base}.{ext}", "wb") as f:
            f.write(b"media")
        return True

    return download_pic


# --------------------------------------------------------------------------- #
# construction / session
# --------------------------------------------------------------------------- #
def test_loader_is_configured_to_fail_fast(loader, tmp_path):
    InstagramDownloader("https://instagram.com/p/X/", str(tmp_path))
    kwargs = loader.call_args.kwargs
    assert kwargs["max_connection_attempts"] == 1
    assert kwargs["request_timeout"] == 30
    assert kwargs["quiet"] is True
    assert isinstance(kwargs["rate_controller"](MagicMock()), FailFastRateController)


def test_session_is_loaded_from_secrets(loader, tmp_path, monkeypatch):
    monkeypatch.setattr(imod, "INSTAGRAM_USERNAME", "bob")
    monkeypatch.setattr(imod, "INSTAGRAM_FILENAME", "/secrets/instaloader-session")
    InstagramDownloader("https://instagram.com/p/X/", str(tmp_path))
    loader.return_value.load_session_from_file.assert_called_once_with("bob", "/secrets/instaloader-session")


def test_session_filename_none(loader, tmp_path, monkeypatch):
    monkeypatch.setattr(imod, "INSTAGRAM_FILENAME", None)
    InstagramDownloader("https://instagram.com/p/X/", str(tmp_path))
    assert loader.return_value.load_session_from_file.call_args.args[1] is None


def test_missing_session_file_falls_back_to_anonymous(loader, tmp_path, logs):
    loader.return_value.load_session_from_file.side_effect = FileNotFoundError("no session")
    InstagramDownloader("https://instagram.com/p/X/", str(tmp_path))
    assert has_log(logs(), "WARNING", "anonymous access")


def test_default_format(loader, tmp_path):
    assert InstagramDownloader("u/", str(tmp_path)).format == "mp4"


def test_fail_fast_rate_controller():
    ctrl = FailFastRateController(MagicMock())
    with pytest.raises(TooManyRequestsException):
        ctrl.handle_429("other")


def test_fail_fast_rate_controller_caps_sleep(mocker):
    sleep = mocker.patch("instaloader.instaloadercontext.time.sleep")
    FailFastRateController(MagicMock()).sleep(600)
    sleep.assert_called_once_with(2)


# --------------------------------------------------------------------------- #
# shortcode extraction
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "url,shortcode",
    [
        ("https://www.instagram.com/p/ABC123/", "ABC123"),
        ("https://www.instagram.com/p/ABC123", "ABC123"),
        ("https://www.instagram.com/p/ABC123/?igsh=MTc4MmM1YmI2Ng==", "ABC123"),
        ("https://www.instagram.com/reel/XyZ_-9/", "XyZ_-9"),
        ("https://www.instagram.com/reels/XyZ_-9/", "XyZ_-9"),
        ("https://www.instagram.com/tv/TV1/", "TV1"),
        ("https://www.instagram.com/someuser/p/C0de/", "C0de"),
        ("https://instagram.com/reel/R1?utm_source=ig_web_copy_link", "R1"),
    ],
)
def test_get_shortcode(loader, tmp_path, url, shortcode):
    assert InstagramDownloader(url, str(tmp_path)).get_shortcode() == shortcode


@pytest.mark.parametrize("url", ["https://www.instagram.com/instagram/", "https://www.instagram.com/stories/x/1/"])
def test_get_shortcode_rejects_non_post_urls(loader, tmp_path, url):
    with pytest.raises(ValueError, match="Unsupported Instagram URL"):
        InstagramDownloader(url, str(tmp_path)).get_shortcode()


# --------------------------------------------------------------------------- #
# routing
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "post,method",
    [(_post(True), "download_video"), (_post(False), "download_image"),
     (_post(False, typename="GraphSidecar"), "download_sidecar")],
)
def test_download_routing(loader, post_cls, tmp_path, mocker, post, method):
    post_cls.from_shortcode.return_value = post
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path))
    mocks = {m: mocker.patch.object(d, m) for m in ("download_video", "download_image", "download_sidecar")}
    d.download()
    post_cls.from_shortcode.assert_called_once_with(loader.return_value.context, "A")
    for name, m in mocks.items():
        if name == method:
            m.assert_called_once_with(post)
        else:
            m.assert_not_called()


@pytest.mark.parametrize("exc", [TooManyRequestsException("429"), ConnectionError("x"), KeyError("data")])
def test_instaloader_failure_falls_back_to_yt_dlp(loader, post_cls, tmp_path, mocker, logs, exc):
    post_cls.from_shortcode.side_effect = exc
    d = InstagramDownloader("https://instagram.com/reel/A/", str(tmp_path))
    fallback = mocker.patch.object(d, "download_with_yt_dlp")
    d.download()
    fallback.assert_called_once_with()
    assert has_log(logs(), "WARNING", "falling back to yt-dlp")


def test_invalid_url_does_not_fall_back(loader, post_cls, tmp_path, mocker):
    d = InstagramDownloader("https://instagram.com/someone/", str(tmp_path))
    fallback = mocker.patch.object(d, "download_with_yt_dlp")
    with pytest.raises(ValueError):
        d.download()
    fallback.assert_not_called()


def test_download_with_yt_dlp(loader, tmp_path, mocker):
    yt = mocker.patch("youtube_downloader.YoutubeDownloader")
    yt.return_value.final_file_name = "/out/reel.mp4"
    yt.return_value.medias_list = []
    d = InstagramDownloader("https://instagram.com/reel/A/", str(tmp_path), format="mp3")
    d.download_with_yt_dlp()
    yt.assert_called_once_with("https://instagram.com/reel/A/", str(tmp_path), format="mp3")
    yt.return_value.download_video.assert_called_once_with()
    assert d.final_file_name == "/out/reel.mp4"


# --------------------------------------------------------------------------- #
# media download
# --------------------------------------------------------------------------- #
def test_download_video(loader, tmp_path, mocker):
    d = InstagramDownloader("https://instagram.com/reel/A/", str(tmp_path), format="mp4")
    dl = mocker.patch.object(d, "download_file")
    post = _post(True)
    d.download_video(post)
    dl.assert_called_once_with(post.video_url, "ABC123", post.date_utc, "mp4")


def test_download_image(loader, tmp_path, mocker):
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path), format="png")
    dl = mocker.patch.object(d, "download_file")
    post = _post(False)
    d.download_image(post)
    dl.assert_called_once_with(post.url, "ABC123", post.date_utc, "jpg")


def test_download_file_same_format(loader, tmp_path, mocker):
    loader.return_value.download_pic.side_effect = _fake_download_pic()
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path), format="jpg")
    conv = mocker.patch("base_downloader.ClassicConverter")
    d.download_file("https://cdn/x.jpg?a=1", "SC1", datetime(2025, 1, 1), "jpg")
    assert d.final_file_name == os.path.join(str(tmp_path), "SC1.jpg")
    loader.return_value.download_pic.assert_called_once_with(
        os.path.join(str(tmp_path), "SC1"), "https://cdn/x.jpg?a=1", datetime(2025, 1, 1)
    )
    conv.assert_not_called()


def test_download_file_converts_to_requested_format(loader, tmp_path, mocker):
    loader.return_value.download_pic.side_effect = _fake_download_pic()
    conv = mocker.patch("base_downloader.ClassicConverter")
    conv.return_value.convert.return_value = True
    conv.return_value.output_file = "/out/SC1_converted.mp3"
    d = InstagramDownloader("https://instagram.com/reel/A/", str(tmp_path), format="mp3")
    d.download_file("https://cdn/v.mp4", "SC1", datetime(2025, 1, 1), "mp4")
    conv.assert_called_once_with(os.path.join(str(tmp_path), "SC1.mp4"), "mp3")
    assert d.final_file_name == "/out/SC1_converted.mp3"


def test_download_file_uses_extension_chosen_by_instaloader(loader, tmp_path, mocker):
    loader.return_value.download_pic.side_effect = _fake_download_pic({"https://cdn/x.jpg": "webp"})
    conv = mocker.patch("base_downloader.ClassicConverter")
    conv.return_value.output_file = "/out/SC1_converted.jpg"
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path), format="jpg")
    d.download_file("https://cdn/x.jpg", "SC1", datetime(2025, 1, 1), "jpg")
    conv.assert_called_once_with(os.path.join(str(tmp_path), "SC1.webp"), "jpg")


def test_download_file_nothing_saved_raises(loader, tmp_path):
    loader.return_value.download_pic.return_value = False
    d = InstagramDownloader("https://instagram.com/p/A/", str(tmp_path), format="jpg")
    with pytest.raises(FileNotFoundError):
        d.download_file("https://cdn/x.jpg", "SC1", datetime(2025, 1, 1), "jpg")


def test_download_sidecar_zips_all_nodes(loader, tmp_path, mocker):
    import zipfile

    loader.return_value.download_pic.side_effect = _fake_download_pic()
    post = _post(False, shortcode="CAR", typename="GraphSidecar")
    img, vid = MagicMock(is_video=False, display_url="https://cdn/1.jpg"), MagicMock(is_video=True, video_url="https://cdn/2.mp4")
    post.get_sidecar_nodes.return_value = [img, vid]
    d = InstagramDownloader("https://instagram.com/p/CAR/", str(tmp_path), format="jpg")
    mocker.patch.object(d, "convert_file")
    d.download_sidecar(post)
    assert d.final_file_name == os.path.join(str(tmp_path), "CAR.zip")
    with zipfile.ZipFile(d.final_file_name) as zf:
        assert sorted(zf.namelist()) == ["CAR_1.jpg", "CAR_2.mp4"]


def test_download_sidecar_empty_raises(loader, tmp_path):
    post = _post(False, typename="GraphSidecar")
    post.get_sidecar_nodes.return_value = []
    with pytest.raises(ValueError, match="No media found"):
        InstagramDownloader("https://instagram.com/p/A/", str(tmp_path)).download_sidecar(post)


# --------------------------------------------------------------------------- #
# anonymous yt-dlp fallback for pictures (photos, carousels)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "node,expected",
    [
        ({"thumbnails": [{"url": "https://c/a.jpg?stp=dst-jpg_s150x150"}, {"url": "https://c/a.jpg?stp=dst-jpg_e35"},
                         {"url": "https://c/a.jpg?stp=dst-jpg_s480x480"}]}, "https://c/a.jpg?stp=dst-jpg_e35"),
        ({"thumbnails": [{"url": "https://c/big", "width": 1080, "height": 1080},
                         {"url": "https://c/small", "width": 320, "height": 320}]}, "https://c/big"),
        ({"thumbnails": [], "thumbnail": "https://c/only.jpg"}, "https://c/only.jpg"),
        ({}, None),
    ],
)
def test_best_image_url(node, expected):
    assert imod.best_image_url(node) == expected


def test_yt_dlp_photo_post_falls_back_to_pictures(loader, tmp_path, mocker):
    from yt_dlp.utils import DownloadError

    yt = mocker.patch("youtube_downloader.YoutubeDownloader")
    yt.return_value.download_video.side_effect = DownloadError("ERROR: [Instagram] X: There is no video in this post")
    d = InstagramDownloader("https://instagram.com/p/X/", str(tmp_path), format="jpg")
    post_dl = mocker.patch.object(d, "download_post_with_yt_dlp")
    d.download_with_yt_dlp()
    post_dl.assert_called_once_with()


def test_yt_dlp_other_errors_are_raised(loader, tmp_path, mocker):
    from yt_dlp.utils import DownloadError

    yt = mocker.patch("youtube_downloader.YoutubeDownloader")
    yt.return_value.download_video.side_effect = DownloadError("ERROR: login required")
    d = InstagramDownloader("https://instagram.com/p/X/", str(tmp_path))
    post_dl = mocker.patch.object(d, "download_post_with_yt_dlp")
    with pytest.raises(DownloadError):
        d.download_with_yt_dlp()
    post_dl.assert_not_called()


class _FakePostYDL:
    def __init__(self, info, downloaded=None):
        self.info, self.downloaded, self.processed = info, downloaded or {}, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download):
        assert download is False
        return self.info

    def process_ie_result(self, node, download):
        self.processed.append(node["id"])
        path = self.downloaded[node["id"]]
        with open(path, "wb") as f:
            f.write(b"video")
        return {**node, "requested_downloads": [{"filepath": path}]}


@pytest.fixture
def post_ydl(mocker):
    def factory(info, downloaded=None):
        fake = _FakePostYDL(info, downloaded)
        opts = {}
        mocker.patch("yt_dlp.YoutubeDL", side_effect=lambda o: (opts.update(o), fake)[1])
        return fake, opts

    return factory


def _image_response(requests_mock, url, content_type="image/jpeg"):
    requests_mock.get(url, content=b"img", headers={"Content-Type": content_type})


def test_post_with_yt_dlp_single_photo(loader, tmp_path, post_ydl, requests_mock, mocker):
    _image_response(requests_mock, "https://c/full.jpg")
    _, opts = post_ydl({"id": "X", "formats": [], "thumbnails": [{"url": "https://c/full.jpg"}],
                        "http_headers": {"User-Agent": "UA"}})
    d = InstagramDownloader("https://instagram.com/p/X/", str(tmp_path), format="jpg")
    conv = mocker.patch.object(d, "convert_file")
    d.download_post_with_yt_dlp()
    assert d.final_file_name == os.path.join(str(tmp_path), "X_1.jpg")
    assert d.medias_list == []
    conv.assert_called_once_with("jpg")
    assert requests_mock.last_request.headers["User-Agent"] == "UA"
    assert opts["ignore_no_formats_error"] is True and "js_runtimes" in opts


def test_post_with_yt_dlp_keeps_served_image_type(loader, tmp_path, post_ydl, requests_mock, mocker):
    _image_response(requests_mock, "https://c/full", "image/webp; charset=binary")
    post_ydl({"id": "X", "thumbnails": [{"url": "https://c/full"}]})
    d = InstagramDownloader("https://instagram.com/p/X/", str(tmp_path), format="png")
    conv = mocker.patch.object(d, "convert_file")
    d.download_post_with_yt_dlp()
    assert d.final_file_name.endswith("X_1.webp")
    conv.assert_called_once_with("webp")


def test_post_with_yt_dlp_carousel_is_zipped(loader, tmp_path, post_ydl, requests_mock, mocker):
    import zipfile

    _image_response(requests_mock, "https://c/1.jpg")
    video_path = str(tmp_path / "CAR_2.mp4")
    fake, _ = post_ydl(
        {"id": "CAR", "_type": "playlist", "entries": [
            {"id": "n1", "thumbnails": [{"url": "https://c/1.jpg"}]},
            {"id": "n2", "formats": [{"url": "https://c/2.mp4"}]},
            None,
            {"id": "n3"},  # nothing downloadable: skipped
        ]},
        {"n2": video_path},
    )
    d = InstagramDownloader("https://instagram.com/p/CAR/", str(tmp_path), format="jpg")
    mocker.patch.object(d, "convert_file")
    d.download_post_with_yt_dlp()
    assert fake.processed == ["n2"]
    assert d.final_file_name == os.path.join(str(tmp_path), "CAR.zip")
    with zipfile.ZipFile(d.final_file_name) as zf:
        assert sorted(zf.namelist()) == ["CAR_1.jpg", "CAR_2.mp4"]


def test_post_with_yt_dlp_nothing_found(loader, tmp_path, post_ydl):
    post_ydl({"id": "X", "entries": []})
    with pytest.raises(ValueError, match="No media found"):
        InstagramDownloader("https://instagram.com/p/X/", str(tmp_path)).download_post_with_yt_dlp()


def test_post_with_yt_dlp_no_info(loader, tmp_path, post_ydl):
    post_ydl(None)
    with pytest.raises(ValueError, match="Could not extract"):
        InstagramDownloader("https://instagram.com/p/X/", str(tmp_path)).download_post_with_yt_dlp()


def test_save_image_http_error(loader, tmp_path, requests_mock):
    import requests

    requests_mock.get("https://c/x.jpg", status_code=403)
    with pytest.raises(requests.HTTPError):
        InstagramDownloader("https://instagram.com/p/X/", str(tmp_path)).save_image("https://c/x.jpg", "X_1")
