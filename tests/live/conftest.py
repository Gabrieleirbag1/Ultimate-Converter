"""Fixtures for opt-in live tests (Internet and/or docker)."""
import os
import shutil
import subprocess
import zipfile

import ffmpeg
import pytest
from PIL import Image

import web
from utils import AUTOTRACE_IMAGE, SPOTDL_IMAGE


@pytest.fixture
def fetch(isolated_fs):
    """Run WebDownloader end-to-end into the isolated output folder."""

    def _fetch(url, fmt, **kwargs):
        w = web.WebDownloader(url, fmt, **kwargs)
        assert w.output_path == str(isolated_fs.output)
        assert w.setup_download() is True, f"download failed for {url} ({fmt})"
        assert os.path.isfile(w.filename), w.filename
        assert os.path.getsize(w.filename) > 0
        assert os.path.dirname(os.path.abspath(w.filename)) == str(isolated_fs.output), "file must land in output/"
        return w.filename

    return _fetch


def streams(path):
    """Media streams by type, ignoring embedded cover art (attached pictures)."""
    return {
        s["codec_type"]: s
        for s in ffmpeg.probe(path)["streams"]
        if not s.get("disposition", {}).get("attached_pic")
    }


def assert_video(path, max_height=None, vcodec=None):
    s = streams(path)
    assert "video" in s, f"no video stream in {path}"
    if max_height:
        assert int(s["video"]["height"]) <= max_height
    if vcodec:
        assert s["video"]["codec_name"] == vcodec
    return s


def assert_audio_only(path, codec):
    s = streams(path)
    assert set(s) == {"audio"}, s.keys()
    assert s["audio"]["codec_name"] == codec


def assert_image(path, pil_format):
    with Image.open(path) as im:
        assert im.format == pil_format
        return im.size


def zip_names(path):
    with zipfile.ZipFile(path) as zf:
        assert zf.testzip() is None
        return zf.namelist()


def _docker_image(name):
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "image", "inspect", name], capture_output=True).returncode == 0


@pytest.fixture
def spotdl_ready():
    import spotify_downloader

    if not _docker_image(SPOTDL_IMAGE):
        pytest.skip(f"docker image '{SPOTDL_IMAGE}' not built (./install.sh)")
    if not (spotify_downloader.SPOTIFY_CLIENT_ID and spotify_downloader.SPOTIFY_CLIENT_SECRET):
        pytest.skip("Spotify credentials missing in src/secrets/spotify.secret")


@pytest.fixture
def autotrace_ready():
    if not _docker_image(AUTOTRACE_IMAGE):
        pytest.skip(f"docker image '{AUTOTRACE_IMAGE}' not built (./install.sh)")
