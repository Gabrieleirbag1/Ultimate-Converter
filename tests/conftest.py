"""Shared fixtures for the Ultimate-Converter test suite.

Design goals:
* never touch the real ``src/uploads``, ``src/output`` or ``src/instance/data.db``;
* never start a docker container (autotrace / inkscape / spotdl) by accident;
* generate the media samples on the fly (no binary committed in the repo).
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.helpers import ANSI_RE, HAS_FFMPEG  # noqa: E402


# --------------------------------------------------------------------------- #
# Application import & in-memory database
# --------------------------------------------------------------------------- #
import app as app_module  # noqa: E402  (needs pythonpath=src)
from db import db  # noqa: E402
from flask_uploads import configure_uploads  # noqa: E402

_flask_app = app_module.app
_flask_app.config.update(
    TESTING=True,
    SQLALCHEMY_DATABASE_URI="sqlite://",
    SERVER_NAME="localhost",
    SECRET_KEY="test-secret",
)
# app.py already called ``db.init_app`` with ``sqlite:///data.db``: Flask-SQLAlchemy
# builds its engines inside init_app, so re-initialise it on the in-memory database.
_flask_app.extensions.pop("sqlalchemy", None)
db.init_app(_flask_app)


def pytest_collection_modifyitems(config, items):
    """Auto-tag tests by folder and let ``network`` tests open sockets."""
    for item in items:
        path = Path(str(item.fspath))
        for folder in ("unit", "functional", "integration"):
            if folder in path.parts:
                item.add_marker(getattr(pytest.mark, folder))
        if item.get_closest_marker("network"):
            item.add_marker(pytest.mark.enable_socket)


# --------------------------------------------------------------------------- #
# Safety nets
# --------------------------------------------------------------------------- #
@pytest.fixture(autouse=True)
def _forbid_docker(request, monkeypatch):
    """Fail loudly if code under test tries to run ``docker`` for real."""
    if request.node.get_closest_marker("docker"):
        yield
        return
    real_run = subprocess.run

    def guarded_run(args, *a, **kw):
        first = args[0] if isinstance(args, (list, tuple)) and args else args
        if isinstance(first, str) and os.path.basename(first) == "docker":
            raise AssertionError(f"Real docker call attempted in a non-docker test: {args!r}")
        return real_run(args, *a, **kw)

    monkeypatch.setattr(subprocess, "run", guarded_run)
    yield


@pytest.fixture(autouse=True)
def isolated_fs(tmp_path, monkeypatch):
    """Redirect every directory computed from ``__file__`` into a tmp tree.

    ``converter``, ``web`` and ``spotify_downloader`` compute their folders with
    ``os.path.dirname(__file__)`` at call time, so patching ``__file__`` is enough.
    """
    import converter
    import spotify_downloader
    import web

    root = tmp_path / "app_root"
    uploads = root / "uploads"
    output = root / "output"
    uploads.mkdir(parents=True)
    output.mkdir(parents=True)

    for module in (converter, web, spotify_downloader):
        monkeypatch.setattr(module, "__file__", str(root / f"{module.__name__}.py"))

    monkeypatch.setitem(_flask_app.config, "UPLOADED_FILES_DEST", str(uploads))
    monkeypatch.setitem(_flask_app.config, "OUTPUT_FILES_DEST", str(output))
    configure_uploads(_flask_app, app_module.files)

    # Run every test from the tmp dir so stray relative writes stay contained.
    monkeypatch.chdir(tmp_path)

    class Dirs:
        pass

    dirs = Dirs()
    dirs.root = root
    dirs.uploads = uploads
    dirs.output = output
    yield dirs


# --------------------------------------------------------------------------- #
# Flask / DB fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture
def flask_app():
    with _flask_app.app_context():
        db.create_all()
        try:
            yield _flask_app
        finally:
            db.session.remove()
            db.drop_all()


@pytest.fixture
def client(flask_app):
    return flask_app.test_client()


@pytest.fixture
def db_session(flask_app):
    return db.session


@pytest.fixture
def make_media(db_session, isolated_fs):
    """Create a Media row backed by a real file in the output folder."""
    from models import Media

    def _make(filename="file.mp3", filetype="mp3", content=b"x" * 2048, filepath=None):
        path = Path(filepath) if filepath else isolated_fs.output / filename
        if content is not None:
            path.write_bytes(content)
        media = Media(
            filename=filename,
            filetype=filetype,
            filepath=str(path),
            filesize=len(content or b""),
        )
        db_session.add(media)
        db_session.commit()
        return media

    return _make


@pytest.fixture
def make_token(db_session):
    """Create a DownloadToken for a media, expiring after ``expires_delta``."""
    from models import DownloadToken

    def _make(media, expires_delta=timedelta(hours=1), token=None):
        import uuid

        tok = DownloadToken(
            token=token or str(uuid.uuid4()),
            filename=media.filename,
            expires_at=datetime.now() + expires_delta,
        )
        db_session.add(tok)
        db_session.commit()
        return tok

    return _make


# --------------------------------------------------------------------------- #
# Log helpers
# --------------------------------------------------------------------------- #
@pytest.fixture
def logs(capsys):
    """Return the captured log lines (ANSI colors stripped) as a list of strings."""

    def _read():
        out = capsys.readouterr().out
        return [ANSI_RE.sub("", line) for line in out.splitlines() if line.strip()]

    return _read


# --------------------------------------------------------------------------- #
# Media samples (generated once per session)
# --------------------------------------------------------------------------- #
def _ffmpeg(*args):
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="session")
def samples(tmp_path_factory):
    """Directory with small, valid media/archive files of each family."""
    from PIL import Image

    d = tmp_path_factory.mktemp("samples")
    files = {}

    img = Image.new("RGB", (64, 48), (200, 30, 30))
    for ext, fmt in (("png", "PNG"), ("jpg", "JPEG"), ("bmp", "BMP")):
        p = d / f"sample.{ext}"
        img.save(p, fmt)
        files[ext] = p

    frames = [Image.new("RGB", (32, 32), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    gif = d / "sample.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=100, loop=0)
    files["gif"] = gif

    svg = d / "sample.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
        '<rect width="10" height="10" fill="red"/></svg>'
    )
    files["svg"] = svg

    corrupt = d / "corrupt.mp4"
    corrupt.write_bytes(b"this is definitely not a video" * 10)
    files["corrupt_mp4"] = corrupt

    payload = {"a.txt": b"hello", "sub/b.txt": b"world"}
    zpath = d / "sample.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        for name, data in payload.items():
            zf.writestr(name, data)
    files["zip"] = zpath

    for ext, mode in (("tar", "w"), ("tar.gz", "w:gz")):
        tpath = d / f"sample.{ext}"
        with tarfile.open(tpath, mode) as tf:
            for name, data in payload.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
        files[ext] = tpath

    bad_zip = d / "corrupt.zip"
    bad_zip.write_bytes(b"PK\x03\x04 broken archive")
    files["corrupt_zip"] = bad_zip

    if HAS_FFMPEG:
        wav = d / "sample.wav"
        _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(wav))
        files["wav"] = wav
        mp4 = d / "sample.mp4"
        _ffmpeg(
            "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(mp4),
        )
        files["mp4"] = mp4

    class Samples(dict):
        dir = d
        archive_payload = payload

    return Samples(files)


@pytest.fixture
def upload(isolated_fs, samples):
    """Copy a sample into the isolated uploads folder and return its name."""

    def _upload(key, name=None):
        src = samples[key]
        dest_name = name or src.name
        shutil.copy(src, isolated_fs.uploads / dest_name)
        return dest_name

    return _upload


# --------------------------------------------------------------------------- #
# Progress tracking
# --------------------------------------------------------------------------- #
@pytest.fixture
def job():
    """Run the test body as if it was a background job: ``progress.report`` updates it."""
    import progress

    current = progress.Job()
    progress._local.job = current
    yield current
    progress._local.job = None
