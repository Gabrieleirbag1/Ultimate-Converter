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
