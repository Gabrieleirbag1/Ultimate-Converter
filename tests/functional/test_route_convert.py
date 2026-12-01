"""POST /convert/ (ManageConversion mocked unless stated otherwise)."""
import io
import os
import re
from unittest.mock import MagicMock

import pytest

import app as app_module
from models import DownloadToken, Media

TOKEN_RE = re.compile(r"/download_page/([0-9a-f-]{36})/$")


@pytest.fixture
def fake_conversion(mocker, isolated_fs):
    """ManageConversion whose converter writes a real output file."""
    state = {"ok": True, "calls": []}

    def factory(filename, output_format, filetype):
        state["calls"].append((filename, output_format, filetype))
        conv = MagicMock()
        conv.input_file = os.path.join(str(isolated_fs.uploads), filename)
        base = filename.rsplit(".", 1)[0]
        conv.output_file_name = f"{base}_converted.{output_format.replace(' (autotrace)', '')}"
        conv.output_file = os.path.join(str(isolated_fs.output), conv.output_file_name)

        def convert():
            if state["ok"]:
                with open(conv.output_file, "wb") as f:
                    f.write(b"converted-bytes")
            return state["ok"]

        conv.convert.side_effect = convert
        mc = MagicMock()
        mc.converter = conv
        return mc

    mocker.patch.object(app_module, "ManageConversion", side_effect=factory)
    return state


def _post(client, filename="photo.png", data=b"\x89PNG fake", fmt="jpg", **extra):
    form = {"file": (io.BytesIO(data), filename)}
    if fmt is not None:
        form["file-format"] = fmt
    form.update(extra)
    return client.post("/convert/", data=form, content_type="multipart/form-data")


def test_success_redirects_to_download_page(client, fake_conversion, isolated_fs):
    r = _post(client)
    assert r.status_code == 302
    m = TOKEN_RE.search(r.headers["Location"])
    assert m, r.headers["Location"]
    token = DownloadToken.query.filter_by(token=m.group(1)).one()
    media = Media.query.one()
    assert token.filename == media.filename == "photo_converted.jpg"
    assert media.filetype == "jpg"
    assert media.filesize == len(b"converted-bytes")
    assert fake_conversion["calls"] == [("photo.png", "jpg", "png")]


def test_uploaded_file_is_removed_after_success(client, fake_conversion, isolated_fs):
    _post(client)
    assert list(isolated_fs.uploads.iterdir()) == []


def test_conversion_failure_flashes_and_cleans_up(client, fake_conversion, flashes, isolated_fs):
    fake_conversion["ok"] = False
    r = _post(client)
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/convert/")
    assert ("error", "An error occurred during the conversion. Please try again.") in flashes()
    assert list(isolated_fs.uploads.iterdir()) == []
    assert Media.query.count() == 0


def test_disallowed_extension(client, fake_conversion, flashes, isolated_fs):
    r = _post(client, filename="virus.exe")
    assert r.status_code == 302
    assert ("error", "File type not allowed.") in flashes()
    assert fake_conversion["calls"] == []
    assert list(isolated_fs.uploads.iterdir()) == []


def test_file_without_extension_is_rejected(client, fake_conversion, flashes):
    _post(client, filename="README")
    assert ("error", "File type not allowed.") in flashes()


def test_output_folder_full(client, fake_conversion, flashes, monkeypatch):
    monkeypatch.setitem(app_module.app.config, "MAX_OUTPUT_FOLDER_SIZE", 5)
    r = _post(client, data=b"0123456789")
    assert r.status_code == 302
    assert ("error", "The total size of the output folder exceeds the maximum allowed size.") in flashes()
    assert fake_conversion["calls"] == []


def test_missing_file_format_is_bad_request(client, fake_conversion):
    assert _post(client, fmt=None).status_code == 400


def test_post_without_file_renders_form(client, fake_conversion):
    r = client.post("/convert/", data={"file-format": "jpg"})
    assert r.status_code == 200
    assert b'name="file"' in r.data
    assert fake_conversion["calls"] == []


def test_double_extension_archive(client, fake_conversion):
    _post(client, filename="backup.tar.gz", data=b"x", fmt="zip")
    assert fake_conversion["calls"] == [("backup.tar.gz", "zip", "tar.gz")]


def test_uppercase_extension(client, fake_conversion):
    _post(client, filename="PHOTO.PNG", fmt="jpg")
    assert fake_conversion["calls"][0][2] == "png"


def test_autotrace_output_format(client, fake_conversion):
    r = _post(client, fmt="svg (autotrace)")
    assert r.status_code == 302
    assert fake_conversion["calls"][0][1] == "svg (autotrace)"
    assert Media.query.one().filetype == "svg (autotrace)"


def test_path_traversal_filename_stays_in_uploads(client, fake_conversion, isolated_fs, tmp_path):
    _post(client, filename="../../evil.png")
    saved_name = fake_conversion["calls"][0][0]
    assert "/" not in saved_name and ".." not in saved_name
    assert not (tmp_path / "evil.png").exists()
    assert not (isolated_fs.root / "evil.png").exists()


def test_same_name_twice_gets_distinct_upload(client, fake_conversion):
    _post(client)
    _post(client)
    first, second = fake_conversion["calls"][0][0], fake_conversion["calls"][1][0]
    assert first == "photo.png"
    # the first upload was removed, so the name can be reused
    assert second in ("photo.png", "photo_1.png")


def test_conversion_reuses_media_row_for_same_output_name(client, fake_conversion, isolated_fs):
    _post(client)
    (isolated_fs.output / "photo_converted.jpg").unlink()
    _post(client)
    assert Media.query.count() == 1
    assert DownloadToken.query.count() == 2


def test_unicode_filename(client, fake_conversion):
    r = _post(client, filename="photo été.png")
    assert r.status_code == 302
    assert Media.query.count() == 1
