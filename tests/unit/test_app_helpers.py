"""Tests for the helper functions defined in src/app.py."""
import os
import uuid
from datetime import datetime, timedelta

import pytest

import app as app_module
from exception import DbError
from models import DownloadToken, Media
from tests.helpers import has_log, known_bug
from utils import ARCHIVE, AUDIO, IMAGE, VECTOR, VIDEO, AUTOTRACE_VECTOR


# --------------------------------------------------------------------------- #
# get_format_category
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "family,category",
    [(AUDIO, "audio"), (VIDEO, "video"), (IMAGE, "image"), (VECTOR, "vector"), (ARCHIVE, "archive")],
)
def test_get_format_category_every_extension(family, category):
    for ext in family:
        assert app_module.get_format_category(ext) == category, ext


@pytest.mark.parametrize("ext", list(AUTOTRACE_VECTOR))
def test_get_format_category_autotrace_outputs_are_vector(ext):
    assert app_module.get_format_category(ext) == "vector"


@pytest.mark.parametrize("ext", ["exe", "", "MP3", ".mp3", "docx", "mp3 (autotrace)"])
def test_get_format_category_unknown(ext):
    assert app_module.get_format_category(ext) is None


# --------------------------------------------------------------------------- #
# get_full_extension
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "filename,expected",
    [
        ("song.mp3", "mp3"),
        ("SONG.MP3", "mp3"),
        ("photo.JpEg", "jpeg"),
        ("photo.jpg", "jpg"),
        ("movie.final.mkv", "mkv"),
        ("drawing.svgz", "svgz"),
        ("drawing.svg", "svg"),
        ("backup.tar.gz", "tar.gz"),
        ("backup.tar.bz2", "tar.bz2"),
        ("backup.tar.xz", "tar.xz"),
        ("backup.tar.lzma", "tar.lzma"),
        ("backup.tgz", "tgz"),
        ("backup.tar", "tar"),
        ("backup.7z", "7z"),
        ("comic.cbz", "cbz"),
        ("vector.pdf", "pdf"),
        ("my file with spaces.wav", "wav"),
        ("émoji_🎵.flac", "flac"),
    ],
)
def test_get_full_extension(filename, expected):
    assert app_module.get_full_extension(filename) == expected


@pytest.mark.parametrize("filename", ["virus.exe", "doc.docx", "noext", "", "archive.gz", "image.heic"])
def test_get_full_extension_unknown(filename):
    assert app_module.get_full_extension(filename) is None


@known_bug("get_full_extension iterates ALLOWED_EXTENSIONS with endswith: 'ts' matches before 'm2ts' (app.py:48)")
def test_get_full_extension_m2ts():
    assert app_module.get_full_extension("clip.m2ts") == "m2ts"


@known_bug("get_full_extension: 'ac3' matches before 'eac3' (app.py:48)")
def test_get_full_extension_eac3():
    assert app_module.get_full_extension("track.eac3") == "eac3"


@known_bug("get_full_extension does not require a dot: 'fichiermp3' is accepted as mp3 (app.py:48)")
def test_get_full_extension_requires_a_dot():
    assert app_module.get_full_extension("fichiermp3") is None


# --------------------------------------------------------------------------- #
# get_folder_size / check_size
# --------------------------------------------------------------------------- #
def test_get_folder_size_empty(tmp_path):
    assert app_module.get_folder_size(str(tmp_path)) == 0


def test_get_folder_size_missing_folder_is_zero(tmp_path):
    assert app_module.get_folder_size(str(tmp_path / "missing")) == 0


def test_get_folder_size_recursive(tmp_path):
    (tmp_path / "a").write_bytes(b"1" * 10)
    sub = tmp_path / "sub" / "deeper"
    sub.mkdir(parents=True)
    (sub / "b").write_bytes(b"2" * 25)
    (tmp_path / "sub" / "c").write_bytes(b"")
    assert app_module.get_folder_size(str(tmp_path)) == 35


class TestCheckSize:
    @pytest.fixture(autouse=True)
    def small_limit(self, monkeypatch, isolated_fs):
        monkeypatch.setitem(app_module.app.config, "MAX_OUTPUT_FOLDER_SIZE", 100)
        (isolated_fs.output / "existing").write_bytes(b"x" * 40)

    def test_below_limit(self):
        assert app_module.check_size(59) is True

    def test_exactly_at_limit_is_allowed(self):
        assert app_module.check_size(60) is True

    def test_above_limit(self):
        assert app_module.check_size(61) is False

    def test_zero_size_file(self):
        assert app_module.check_size(0) is True


def test_default_limits():
    cfg = app_module.app.config
    assert cfg["MAX_CONTENT_LENGTH"] == 1024 ** 3
    assert cfg["MAX_OUTPUT_FOLDER_SIZE"] == 20 * 1024 ** 3


# --------------------------------------------------------------------------- #
# sanitize_filename
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", ["simple.mp3", "accentué é à ç.mp4", "日本語.png", "emoji 🎵.mp3", ""])
def test_sanitize_filename_keeps_valid_utf8(name):
    assert app_module.sanitize_filename(name) == name


@pytest.mark.parametrize(
    "name,expected",
    [("bad\udcff.mp3", "bad_.mp3"), ("\udc00\udcff", "__"), ("a\udc80b\udcffc", "a_b_c")],
)
def test_sanitize_filename_replaces_surrogates(name, expected):
    assert app_module.sanitize_filename(name) == expected


def test_sanitize_filename_result_is_encodable():
    out = app_module.sanitize_filename("x\udcffy🎵")
    out.encode("utf-8")


# --------------------------------------------------------------------------- #
# create_media
# --------------------------------------------------------------------------- #
def test_create_media_inserts_row(db_session, isolated_fs):
    f = isolated_fs.output / "out.mp3"
    f.write_bytes(b"a" * 123)
    app_module.create_media("out.mp3", "mp3", str(f))
    m = Media.query.one()
    assert (m.filename, m.filetype, m.filepath, m.filesize) == ("out.mp3", "mp3", str(f), 123)


def test_create_media_updates_existing_row(db_session, isolated_fs):
    f1 = isolated_fs.output / "out.mp3"
    f1.write_bytes(b"a" * 10)
    app_module.create_media("out.mp3", "mp3", str(f1))
    f2 = isolated_fs.output / "other.bin"
    f2.write_bytes(b"b" * 99)
    app_module.create_media("out.mp3", "wav", str(f2))
    assert Media.query.count() == 1
    m = Media.query.one()
    assert (m.filetype, m.filepath, m.filesize) == ("wav", str(f2), 99)


def test_create_media_sanitizes_filename(db_session, isolated_fs):
    f = isolated_fs.output / "x.mp3"
    f.write_bytes(b"a")
    app_module.create_media("bad\udcff.mp3", "mp3", str(f))
    assert Media.query.one().filename == "bad_.mp3"


def test_create_media_missing_file_raises(db_session, isolated_fs):
    with pytest.raises(FileNotFoundError):
        app_module.create_media("ghost.mp3", "mp3", str(isolated_fs.output / "ghost.mp3"))


# --------------------------------------------------------------------------- #
# create_token
# --------------------------------------------------------------------------- #
class _FrozenDatetime(datetime):
    FROZEN = datetime(2026, 1, 2, 3, 4, 5)

    @classmethod
    def now(cls, tz=None):
        return cls.FROZEN


def test_create_token_returns_uuid_and_expires_in_one_hour(db_session, make_media, monkeypatch):
    make_media("song.mp3")
    monkeypatch.setattr(app_module, "datetime", _FrozenDatetime)
    token = app_module.create_token("/whatever/path/song.mp3")
    assert str(uuid.UUID(token)) == token
    row = DownloadToken.query.filter_by(token=token).one()
    assert row.filename == "song.mp3"
    assert row.expires_at == _FrozenDatetime.FROZEN + timedelta(hours=1)


def test_create_token_tokens_are_unique(db_session, make_media):
    make_media("song.mp3")
    tokens = {app_module.create_token("song.mp3") for _ in range(5)}
    assert len(tokens) == 5
    assert DownloadToken.query.count() == 5


def test_create_token_uses_sanitized_basename(db_session, make_media):
    make_media("bad_.mp3")
    token = app_module.create_token("/out/bad\udcff.mp3")
    assert DownloadToken.query.filter_by(token=token).one().filename == "bad_.mp3"


def test_create_token_without_media_raises_dberror(db_session, logs):
    with pytest.raises(DbError, match="ghost.mp3"):
        app_module.create_token("/out/ghost.mp3")
    assert has_log(logs(), "CRITICAL", "ghost.mp3")
    assert DownloadToken.query.count() == 0


# --------------------------------------------------------------------------- #
# remove_uploaded_file
# --------------------------------------------------------------------------- #
def test_remove_uploaded_file_existing(tmp_path):
    f = tmp_path / "up.png"
    f.write_bytes(b"x")
    app_module.remove_uploaded_file(str(f))
    assert not f.exists()


def test_remove_uploaded_file_missing_is_noop(tmp_path):
    app_module.remove_uploaded_file(str(tmp_path / "nope"))


def test_app_static_configuration():
    cfg = app_module.app.config
    assert cfg["UPLOADED_FILES_DEST"].endswith("uploads")
    assert cfg["OUTPUT_FILES_DEST"].endswith("output")
    assert os.path.isabs(cfg["OUTPUT_FILES_DEST"])
