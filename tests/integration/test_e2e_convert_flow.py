"""End-to-end: upload -> real conversion -> download page -> file download."""
import io
import re

from PIL import Image

from models import DownloadToken, Media
from tests.helpers import requires_ffmpeg

TOKEN_RE = re.compile(r"/download_page/([0-9a-f-]{36})/$")


@requires_ffmpeg
def test_png_to_jpg_full_flow(client, samples, isolated_fs):
    data = samples["png"].read_bytes()
    r = client.post(
        "/convert/",
        data={"file": (io.BytesIO(data), "picture.png"), "file-format": "jpg"},
        content_type="multipart/form-data",
    )
    assert r.status_code == 302, r.data
    token = TOKEN_RE.search(r.headers["Location"]).group(1)

    page = client.get(f"/download_page/{token}/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "picture_converted.jpg" in html
    assert "<img" in html

    dl = client.get(f"/download/{token}/")
    assert dl.status_code == 200
    assert dl.data[:2] == b"\xff\xd8", "JPEG magic bytes"
    with Image.open(io.BytesIO(dl.data)) as im:
        assert im.format == "JPEG"
        assert im.size == (64, 48)
    dl.close()

    assert list(isolated_fs.uploads.iterdir()) == [], "upload must be cleaned"
    assert (isolated_fs.output / "picture_converted.jpg").exists()
    assert Media.query.count() == 1
    assert DownloadToken.query.count() == 1


@requires_ffmpeg
def test_wav_to_mp3_full_flow(client, samples):
    r = client.post(
        "/convert/",
        data={"file": (io.BytesIO(samples["wav"].read_bytes()), "tone.wav"), "file-format": "mp3"},
        content_type="multipart/form-data",
    )
    token = TOKEN_RE.search(r.headers["Location"]).group(1)
    html = client.get(f"/download_page/{token}/").get_data(as_text=True)
    assert "audio/mpeg" in html
    dl = client.get(f"/download/{token}/")
    assert dl.data[:3] == b"ID3" or dl.data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
    dl.close()


def test_zip_to_tar_full_flow(client, samples):
    r = client.post(
        "/convert/",
        data={"file": (io.BytesIO(samples["zip"].read_bytes()), "bundle.zip"), "file-format": "tar"},
        content_type="multipart/form-data",
    )
    assert r.status_code == 302
    token = TOKEN_RE.search(r.headers["Location"]).group(1)
    dl = client.get(f"/download/{token}/")
    assert dl.status_code == 200
    assert dl.data[257:262] == b"ustar"
    dl.close()


@requires_ffmpeg
def test_corrupt_upload_flashes_error(client, samples, isolated_fs):
    r = client.post(
        "/convert/",
        data={"file": (io.BytesIO(samples["corrupt_mp4"].read_bytes()), "broken.mp4"), "file-format": "avi"},
        content_type="multipart/form-data",
    )
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/convert/")
    with client.session_transaction() as s:
        assert ("error", "An error occurred during the conversion. Please try again.") in s["_flashes"]
    assert Media.query.count() == 0
    assert list(isolated_fs.uploads.iterdir()) == []
