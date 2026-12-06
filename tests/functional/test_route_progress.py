"""Forms posted by progress.js: background jobs polled on GET /progress/<job_id>/."""
import io
import os
import re
from unittest.mock import MagicMock

import pytest

import app as app_module
import progress
from models import DownloadToken

XHR = {"X-Requested-With": "XMLHttpRequest"}
TOKEN_RE = re.compile(r"/download_page/([0-9a-f-]{36})/$")


@pytest.fixture
def fake_conversion(mocker, isolated_fs):
    state = {"ok": True}

    def factory(filename, output_format, filetype):
        conv = MagicMock()
        conv.input_file = os.path.join(str(isolated_fs.uploads), filename)
        conv.output_file_name = f"{filename.rsplit('.', 1)[0]}_converted.{output_format}"
        conv.output_file = os.path.join(str(isolated_fs.output), conv.output_file_name)

        def convert():
            progress.report("Converting", 0.5)
            if state["ok"]:
                with open(conv.output_file, "wb") as f:
                    f.write(b"converted")
            return state["ok"]

        conv.convert.side_effect = convert
        return MagicMock(converter=conv)

    mocker.patch.object(app_module, "ManageConversion", side_effect=factory)
    return state


@pytest.fixture
def fake_web(mocker, isolated_fs):
    state = {"ok": True}

    class FakeWeb:
        def __init__(self, url, filetype, resolution="best", codec="best"):
            self.medias_list = []
            self.warnings = list(state.get("warnings", []))

        def setup_download(self):
            progress.report("Downloading", 0.3)
            if not state["ok"]:
                return None
            self.filename = str(isolated_fs.output / "video.mp4")
            with open(self.filename, "wb") as f:
                f.write(b"downloaded")
            return True

    mocker.patch.object(app_module, "WebDownloader", FakeWeb)
    return state


def _post_convert(client, filename="photo.png"):
    form = {"file": (io.BytesIO(b"\x89PNG fake"), filename), "file-format": "jpg"}
    return client.post("/convert/", data=form, content_type="multipart/form-data", headers=XHR)


def _post_web(client):
    return client.post("/web/", data={"url": "https://youtu.be/abc", "file-format": "mp4"}, headers=XHR)


def _finished_state(client, response):
    assert response.status_code == 202
    job_id = response.get_json()["job_id"]
    assert progress.get_job(job_id).wait(5)
    r = client.get(f"/progress/{job_id}/")
    assert r.status_code == 200
    return r.get_json()


def test_convert_runs_in_background(client, fake_conversion, isolated_fs):
    state = _finished_state(client, _post_convert(client))
    assert (state["status"], state["percent"]) == ("done", 100.0)
    token = TOKEN_RE.search(state["redirect"]).group(1)
    assert DownloadToken.query.filter_by(token=token).one().filename == "photo_converted.jpg"
    assert list(isolated_fs.uploads.iterdir()) == []


def test_convert_failure_is_reported(client, fake_conversion, isolated_fs):
    fake_conversion["ok"] = False
    state = _finished_state(client, _post_convert(client))
    assert state["status"] == "error"
    assert state["error"] == "An error occurred during the conversion. Please try again."
    assert "redirect" not in state
    assert list(isolated_fs.uploads.iterdir()) == []


def test_convert_validation_error_is_json(client, fake_conversion):
    r = _post_convert(client, filename="notes.txt")
    assert r.status_code == 400
    assert r.get_json() == {"error": "File type not allowed."}


def test_web_runs_in_background(client, fake_web):
    state = _finished_state(client, _post_web(client))
    assert state["status"] == "done"
    token = TOKEN_RE.search(state["redirect"]).group(1)
    assert DownloadToken.query.filter_by(token=token).one().filename == "video.mp4"


def test_web_warnings_are_shown_on_download_page(client, fake_web):
    fake_web["warnings"] = ["3 of the 10 items of the playlist could not be downloaded"]
    state = _finished_state(client, _post_web(client))
    assert state["status"] == "done"
    page = client.get(state["redirect"]).get_data(as_text=True)
    assert "3 of the 10 items of the playlist could not be downloaded" in page
    assert "Heads up!" in page
    # Shown only once
    assert "3 of the 10 items" not in client.get(state["redirect"]).get_data(as_text=True)


def test_web_failure_is_reported(client, fake_web):
    fake_web["ok"] = False
    state = _finished_state(client, _post_web(client))
    assert state["error"] == "An error occurred during the download. Please try again."


def test_progress_of_running_job(client):
    job = progress.Job()
    job.update("Downloading", 0.42, "2/5")
    progress._jobs[job.id] = job
    try:
        state = client.get(f"/progress/{job.id}/").get_json()
    finally:
        del progress._jobs[job.id]
    assert state == {"id": job.id, "status": "running", "stage": "Downloading", "percent": 42.0, "detail": "2/5", "error": None}


def test_unknown_job_is_404(client):
    r = client.get("/progress/does-not-exist/")
    assert r.status_code == 404
    assert "error" in r.get_json()
