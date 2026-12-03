"""Front-end (utils.js / templates) and back-end (utils.py) must agree on formats."""
import re

import pytest

import utils
from tests.helpers import SRC_DIR
from youtube_downloader import YoutubeDownloader

UTILS_JS = (SRC_DIR / "static" / "scripts" / "utils.js").read_text()
WEB_HTML = (SRC_DIR / "templates" / "web.html").read_text()


def _js_list(key):
    m = re.search(rf"\b{key}\s*:\s*\[(.*?)\]", UTILS_JS, re.S)
    assert m, f"formats.{key} not found in utils.js"
    return re.findall(r"'([^']*)'", m.group(1))


@pytest.mark.parametrize(
    "key,expected",
    [("audio", utils.AUDIO), ("video", utils.VIDEO), ("image", utils.IMAGE),
     ("vector", utils.VECTOR), ("archive", utils.ARCHIVE)],
)
def test_js_formats_match_python(key, expected):
    assert _js_list(key) == list(expected)


def test_js_autotrace_formats_match_python():
    assert _js_list("autotrace_vector") == [f"{k} (autotrace)" for k in utils.AUTOTRACE_VECTOR]


def _options(select_id):
    m = re.search(rf'<select id="{select_id}".*?</select>', WEB_HTML, re.S)
    assert m
    return re.findall(r'<option value="([^"]+)"', m.group(0))


def test_resolution_options_are_valid():
    values = _options("resolution")
    assert values[0] == "best"
    for v in values[1:]:
        assert v.isdigit()
        fmt = YoutubeDownloader("u", "/tmp", resolution=v).get_yt_dlp_format()
        assert f"[height<={v}]" in fmt


def test_codec_options_are_valid():
    values = _options("codec")
    assert values[0] == "best"
    assert set(values[1:]) <= {"avc", "vp9", "av01", "hevc", "h264"}
    for v in values[1:]:
        assert f"[vcodec^={v}]" in YoutubeDownloader("u", "/tmp", codec=v).get_yt_dlp_format()


def test_web_js_supported_sites_match_backend_routing():
    """SITE_DOMAINS in web.js must list exactly the domains routed by web.py."""
    import web

    web_js = (SRC_DIR / "static" / "scripts" / "web.js").read_text()
    block = re.search(r"const SITE_DOMAINS = \{(.*?)\};", web_js, re.S)
    assert block, "SITE_DOMAINS not found in web.js"
    js = dict(re.findall(r"(\w+):\s*\[([^\]]*)\]", block.group(1)))
    js = {site: set(re.findall(r"'([^']+)'", domains)) for site, domains in js.items()}
    assert js["Youtube"] | js["TikTok"] == set(web.YOUTUBE_DOMAINS)
    assert js["Reddit"] == set(web.REDDIT_DOMAINS)
    assert js["Twitter"] == set(web.TWITTER_DOMAINS)
    assert js["Instagram"] == set(web.INSTAGRAM_DOMAINS)
    assert js["Spotify"] == set(web.SPOTIFY_DOMAINS)
    assert js["SoundCloud"] == set(web.SOUNDCLOUD_DOMAINS)
