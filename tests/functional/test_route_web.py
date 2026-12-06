"""POST /web/ (WebDownloader mocked)."""
import re

import pytest

import app as app_module
from models import DownloadToken, Media

TOKEN_RE = re.compile(r"/download_page/([0-9a-f-]{36})/$")


@pytest.fixture
def fake_web(mocker, isolated_fs):
    state = {"ok": True, "filename": None, "content": b"downloaded", "write": True, "args": None, "warnings": []}

    class FakeWeb:
        def __init__(self, url, filetype, resolution="best", codec="best"):
            state["args"] = (url, filetype, resolution, codec)
            self.medias_list = []
            self.warnings = list(state["warnings"])

        def setup_download(self):
            if not state["ok"]:
                return None
            path = state["filename"] or str(isolated_fs.output / "video.mp4")
            if state["write"]:
                with open(path, "wb") as f:
                    f.write(state["content"])
            self.filename = path
            return True

    mocker.patch.object(app_module, "WebDownloader", FakeWeb)
    return state


def _post(client, **form):
    data = {"url": "https://youtu.be/abc", "file-format": "mp4"}
    data.update(form)
    return client.post("/web/", data=data)


def test_success(client, fake_web):
    r = _post(client)
    assert r.status_code == 302
    token = TOKEN_RE.search(r.headers["Location"]).group(1)
    assert DownloadToken.query.filter_by(token=token).one().filename == "video.mp4"
    m = Media.query.one()
    assert (m.filetype, m.filesize) == ("mp4", len(b"downloaded"))


def test_warnings_are_flashed(client, fake_web):
    fake_web["warnings"] = ["2 of the 5 items of the playlist could not be downloaded"]
    r = _post(client)
    page = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "2 of the 5 items of the playlist could not be downloaded" in page
    assert "Heads up!" in page


def test_default_resolution_and_codec(client, fake_web):
    _post(client)
    assert fake_web["args"] == ("https://youtu.be/abc", "mp4", "best", "best")


def test_resolution_and_codec_forwarded(client, fake_web):
    _post(client, resolution="720", codec="vp9")
    assert fake_web["args"][2:] == ("720", "vp9")


def test_filetype_basename_is_stored(client, fake_web):
    _post(client, **{"file-format": "video/mp4"})
    assert Media.query.one().filetype == "mp4"


def test_download_failure(client, fake_web, flashes):
    fake_web["ok"] = False
    r = _post(client)
    assert r.headers["Location"].endswith("/web/")
    assert ("error", "An error occurred during the download. Please try again.") in flashes()


def test_file_missing_after_download(client, fake_web, flashes, isolated_fs):
    fake_web["write"] = False
    fake_web["filename"] = str(isolated_fs.output / "ghost.mp4")
    r = _post(client)
    assert r.headers["Location"].endswith("/web/")
    assert ("error", "The file could not be downloaded. Please check the URL and try again.") in flashes()


def test_output_folder_full_removes_file(client, fake_web, flashes, isolated_fs, monkeypatch):
    monkeypatch.setitem(app_module.app.config, "MAX_OUTPUT_FOLDER_SIZE", 1)
    r = _post(client)
    assert r.headers["Location"].endswith("/web/")
    assert ("error", "The total size of the output folder exceeds the maximum allowed size.") in flashes()
    assert not (isolated_fs.output / "video.mp4").exists()
    assert Media.query.count() == 0


def test_surrogate_filename_is_renamed(client, fake_web, isolated_fs):
    bad = str(isolated_fs.output).encode() + b"/bad\xff.mp4"
    fake_web["filename"] = bad.decode("utf-8", "surrogateescape")
    r = _post(client)
    assert r.status_code == 302
    assert (isolated_fs.output / "bad_.mp4").exists()
    assert Media.query.one().filename == "bad_.mp4"


def test_rename_failure_flashes_and_cleans_up(client, fake_web, isolated_fs, mocker, logs):
    bad = str(isolated_fs.output).encode() + b"/bad\xff.mp4"
    fake_web["filename"] = bad.decode("utf-8", "surrogateescape")
    mocker.patch.object(app_module.os, "rename", side_effect=OSError("read-only"))
    r = _post(client)
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/web/")
    assert any("Error renaming file" in line for line in logs())
    assert Media.query.count() == 0
    assert list(isolated_fs.output.iterdir()) == [], "unsaved download must be removed"


def test_get_does_not_download(client, fake_web):
    assert client.get("/web/").status_code == 200
    assert fake_web["args"] is None


def test_post_without_url_renders_form(client, fake_web):
    r = client.post("/web/", data={"file-format": "mp4"})
    assert r.status_code == 200
    assert fake_web["args"] is None


def test_missing_file_format_is_bad_request(client, fake_web):
    assert client.post("/web/", data={"url": "https://youtu.be/x"}).status_code == 400
