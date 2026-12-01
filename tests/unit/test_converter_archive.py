"""Tests for converter.ArchiveConverter with patoolib mocked."""
import os

import patoolib
import pytest

import converter
from converter import ArchiveConverter
from tests.helpers import has_log


@pytest.fixture
def patool(mocker):
    extract = mocker.patch.object(converter.patoolib, "extract_archive")
    create = mocker.patch.object(converter.patoolib, "create_archive")
    return extract, create


def test_success_extracts_then_repacks_from_temp_dir(isolated_fs, patool, logs):
    extract, create = patool
    seen = {}

    def fake_create(out, files):
        seen["cwd"] = os.getcwd()
        seen["args"] = (out, files)

    create.side_effect = fake_create
    cwd_before = os.getcwd()
    c = ArchiveConverter("pack.zip", "tar.gz")
    assert c.convert() is True

    outdir = extract.call_args.kwargs["outdir"]
    extract.assert_called_once_with(c.input_file, outdir=outdir)
    assert seen["cwd"] == outdir
    assert seen["args"] == (c.output_file, (".",))
    assert os.getcwd() == cwd_before
    assert not os.path.exists(outdir), "temporary extraction dir must be removed"
    assert c.output_file_name == "pack_converted.tar.gz"
    assert has_log(logs(), "INFO", "pack_converted.tar.gz")


def test_patool_error_returns_false(isolated_fs, patool, logs):
    extract, _ = patool
    extract.side_effect = patoolib.util.PatoolError("corrupt")
    assert ArchiveConverter("pack.zip", "7z").convert() is False
    assert has_log(logs(), "ERROR", "corrupt")


def test_unexpected_error_returns_false(isolated_fs, patool, logs):
    extract, _ = patool
    extract.side_effect = RuntimeError("weird")
    assert ArchiveConverter("pack.zip", "7z").convert() is False
    assert has_log(logs(), "ERROR", "weird")


def test_cwd_restored_when_repack_fails(isolated_fs, patool):
    _, create = patool
    create.side_effect = patoolib.util.PatoolError("cannot create")
    cwd_before = os.getcwd()
    try:
        c = ArchiveConverter("pack.zip", "7z")
        assert c.convert() is False
        assert os.getcwd() == cwd_before
        assert [p.name for p in isolated_fs.output.iterdir()] == []
    finally:
        os.chdir(cwd_before)


def test_temp_dir_removed_when_extraction_fails(isolated_fs, patool):
    extract, _ = patool
    extract.side_effect = patoolib.util.PatoolError("corrupt")
    ArchiveConverter("pack.zip", "7z").convert()
    assert list(isolated_fs.output.iterdir()) == []
