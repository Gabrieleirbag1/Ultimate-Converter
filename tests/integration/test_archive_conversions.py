"""Real archive conversions through ArchiveConverter (patool + system tools)."""
import os
import tarfile
import zipfile

import patoolib
import pytest

from converter import ArchiveConverter
from tests.helpers import requires_7z


def _extract_all(path, dest):
    patoolib.extract_archive(path, outdir=str(dest), verbosity=-1, interactive=False)
    out = {}
    for root, _, files in os.walk(dest):
        for f in files:
            full = os.path.join(root, f)
            out[os.path.relpath(full, dest).replace(os.sep, "/")] = open(full, "rb").read()
    return out


def _check(samples, output_file, tmp_path):
    files = _extract_all(output_file, tmp_path / "check")
    assert files == samples.archive_payload


def test_zip_to_tar_gz(upload, samples, tmp_path):
    c = ArchiveConverter(upload("zip"), "tar.gz")
    assert c.convert() is True
    assert tarfile.is_tarfile(c.output_file)
    _check(samples, c.output_file, tmp_path)


def test_tar_to_zip(upload, samples, tmp_path):
    c = ArchiveConverter(upload("tar"), "zip")
    assert c.convert() is True
    assert zipfile.is_zipfile(c.output_file)
    _check(samples, c.output_file, tmp_path)


def test_tar_gz_to_tar(upload, samples, tmp_path):
    c = ArchiveConverter(upload("tar.gz"), "tar")
    assert c.convert() is True
    _check(samples, c.output_file, tmp_path)


@pytest.mark.parametrize("target", ["tar.bz2", "tar.xz"])
def test_zip_to_compressed_tar(upload, samples, tmp_path, target):
    c = ArchiveConverter(upload("zip"), target)
    assert c.convert() is True
    _check(samples, c.output_file, tmp_path)


@requires_7z
def test_zip_to_7z(upload, samples, tmp_path):
    c = ArchiveConverter(upload("zip"), "7z")
    assert c.convert() is True
    with open(c.output_file, "rb") as f:
        assert f.read(6) == b"7z\xbc\xaf\x27\x1c"
    _check(samples, c.output_file, tmp_path)


def test_no_leftover_temp_dir(upload, isolated_fs):
    c = ArchiveConverter(upload("zip"), "tar")
    assert c.convert() is True
    assert sorted(p.name for p in isolated_fs.output.iterdir()) == [os.path.basename(c.output_file)]


def test_cwd_is_restored(upload):
    before = os.getcwd()
    ArchiveConverter(upload("zip"), "tar").convert()
    assert os.getcwd() == before


def test_corrupt_zip_returns_false(upload):
    assert ArchiveConverter(upload("corrupt_zip"), "tar").convert() is False
