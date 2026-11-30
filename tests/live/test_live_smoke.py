"""Opt-in smoke tests needing Internet or docker images.

Excluded from PR CI (``-m "not network and not docker"``). Run manually:
    pytest -m network        # needs Internet
    pytest -m docker         # needs `./install.sh` images (autotrace, inkscape)
"""
import shutil
import subprocess

import pytest

from tests.helpers import requires_ffmpeg


@pytest.mark.network
def test_youtube_metadata_extraction():
    from yt_dlp import YoutubeDL

    with YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
        info = ydl.extract_info("https://www.youtube.com/watch?v=jNQXAC9IVRw", download=False)
    assert info["id"] == "jNQXAC9IVRw"


@pytest.mark.network
def test_reddit_json_api_reachable():
    import requests

    from reddit_downloader import REDDIT_HEADERS

    r = requests.get("https://www.reddit.com/r/pics/top.json?limit=1", headers=REDDIT_HEADERS, timeout=15)
    assert r.status_code in (200, 403, 429)


def _image_exists(name):
    if not shutil.which("docker"):
        return False
    res = subprocess.run(["docker", "image", "inspect", name], capture_output=True)
    return res.returncode == 0


@pytest.mark.docker
@requires_ffmpeg
def test_autotrace_real(upload):
    if not _image_exists("autotrace"):
        pytest.skip("autotrace image not built")
    from converter import ImageToVectorConverter

    c = ImageToVectorConverter(upload("png"), "svg")
    assert c.convert() is True
    with open(c.output_file) as f:
        assert "<svg" in f.read()
