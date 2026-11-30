"""Tests for src/file_manager.py (zip creation for playlists/albums)."""
import os
import zipfile

import pytest

import file_manager
from file_manager import FileManager
from tests.helpers import has_log


@pytest.fixture
def out(tmp_path):
    d = tmp_path / "out"
    d.mkdir()
    return d


def _touch(d, name, data=b"data"):
    p = d / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_init_stores_attributes(out):
    fm = FileManager(["a"], str(out), "title")
    assert (fm.media_files, fm.output_path, fm.media_title) == (["a"], str(out), "title")


class TestUniqueOutputFile:
    def test_simple_title(self, out):
        fm = FileManager([], str(out), "My Playlist")
        fm.get_unique_output_file()
        assert fm.zip_final_filename == os.path.join(str(out), "My Playlist.zip")

    @pytest.mark.parametrize("char", list('|:*?"<>\\/'))
    def test_forbidden_characters_are_replaced(self, out, char):
        fm = FileManager([], str(out), f"a{char}b")
        fm.get_unique_output_file()
        assert os.path.basename(fm.zip_final_filename) == "a_b.zip"
        assert os.path.dirname(fm.zip_final_filename) == str(out)

    def test_non_ascii_is_replaced(self, out):
        fm = FileManager([], str(out), "Café 🎵")
        fm.get_unique_output_file()
        assert os.path.basename(fm.zip_final_filename) == "Caf_ _.zip"

    def test_surrogates_are_replaced(self, out):
        fm = FileManager([], str(out), "x\udcffy")
        fm.get_unique_output_file()
        assert os.path.basename(fm.zip_final_filename) == "x_y.zip"

    def test_collision_adds_random_suffix(self, out, monkeypatch):
        _touch(out, "T.zip")
        _touch(out, "T_1.zip")
        numbers = iter([1, 2])
        monkeypatch.setattr(file_manager.random, "randint", lambda a, b: next(numbers))
        fm = FileManager([], str(out), "T")
        fm.get_unique_output_file()
        assert fm.zip_final_filename == os.path.join(str(out), "T_2.zip")


class TestMakeArchive:
    def test_zip_contains_files_by_basename_and_sources_are_removed(self, out):
        a = _touch(out, "a.mp3", b"AAA")
        b = _touch(out, "sub/b.mp3", b"BBB")
        fm = FileManager([str(a), str(b)], str(out), "album")
        fm.make_archive()
        with zipfile.ZipFile(fm.zip_final_filename) as zf:
            assert sorted(zf.namelist()) == ["a.mp3", "b.mp3"]
            assert zf.read("a.mp3") == b"AAA"
            assert zf.read("b.mp3") == b"BBB"
        assert not a.exists() and not b.exists()

    def test_relative_names_are_resolved_against_output_path(self, out):
        _touch(out, "rel.mp3", b"R")
        fm = FileManager(["rel.mp3"], str(out), "album")
        fm.make_archive()
        with zipfile.ZipFile(fm.zip_final_filename) as zf:
            assert zf.namelist() == ["rel.mp3"]

    def test_missing_files_are_skipped(self, out, capsys):
        a = _touch(out, "a.mp3")
        fm = FileManager([str(a), str(out / "missing.mp3")], str(out), "album")
        fm.make_archive()
        with zipfile.ZipFile(fm.zip_final_filename) as zf:
            assert zf.namelist() == ["a.mp3"]

    def test_empty_list_creates_empty_zip(self, out):
        fm = FileManager([], str(out), "empty")
        fm.make_archive()
        with zipfile.ZipFile(fm.zip_final_filename) as zf:
            assert zf.namelist() == []

    def test_logs_each_added_file(self, out, logs):
        a = _touch(out, "a.mp3")
        FileManager([str(a)], str(out), "album").make_archive()
        assert has_log(logs(), "DEBUG", "a.mp3")

    def test_does_not_overwrite_existing_zip(self, out):
        existing = _touch(out, "album.zip", b"keep me")
        a = _touch(out, "a.mp3")
        fm = FileManager([str(a)], str(out), "album")
        fm.make_archive()
        assert fm.zip_final_filename != str(existing)
        assert existing.read_bytes() == b"keep me"


def test_remove_uploaded_file_missing_is_silent(out):
    FileManager([], str(out), "t").remove_uploaded_file(str(out / "nope"))


def test_remove_uploaded_file_removes(out):
    f = _touch(out, "x")
    FileManager([], str(out), "t").remove_uploaded_file(str(f))
    assert not f.exists()


def test_make_archive_reports_progress(out, job, mocker):
    files = [str(_touch(out, n)) for n in ("a.mp3", "b.mp3")]
    spy = mocker.spy(job, "update")
    FileManager(files, str(out), "album").make_archive()
    assert job.stage == "Creating archive"
    assert [c.args[1] for c in spy.call_args_list] == [0, 0, 0.5]
