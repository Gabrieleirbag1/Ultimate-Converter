"""Tests for converter.ManageConversion routing."""
import pytest

import converter
from converter import ManageConversion


@pytest.fixture
def mocks(mocker):
    return {
        name: mocker.patch.object(converter, name)
        for name in ("ImageToVectorConverter", "VectorConverter", "ArchiveConverter", "ClassicConverter")
    }


def _only(mocks, name):
    for n, m in mocks.items():
        if n == name:
            m.assert_called_once()
        else:
            m.assert_not_called()


@pytest.mark.parametrize("fmt", ["svg (autotrace)", "pdf (autotrace)", "mif (autotrace)", "eps (autotrace)"])
def test_autotrace_outputs(mocks, fmt):
    mc = ManageConversion("img.png", fmt, "png")
    _only(mocks, "ImageToVectorConverter")
    mocks["ImageToVectorConverter"].assert_called_once_with("img.png", fmt.replace(" (autotrace)", ""))
    assert mc.converter is mocks["ImageToVectorConverter"].return_value


@pytest.mark.parametrize(
    "inp,out",
    [("svg", "pdf"), ("pdf", "png"), ("eps", "svg"), ("png", "svg"), ("jpg", "pdf"), ("svg", "jpg")],
)
def test_vector_routes(mocks, inp, out):
    ManageConversion(f"f.{inp}", out, inp)
    _only(mocks, "VectorConverter")
    mocks["VectorConverter"].assert_called_once_with(f"f.{inp}", out, inp)


@pytest.mark.parametrize("inp,out", [("zip", "7z"), ("tar.gz", "zip"), ("7z", "tar"), ("tgz", "tar.xz")])
def test_archive_routes(mocks, inp, out):
    ManageConversion(f"f.{inp}", out, inp)
    _only(mocks, "ArchiveConverter")
    mocks["ArchiveConverter"].assert_called_once_with(f"f.{inp}", out)


@pytest.mark.parametrize(
    "inp,out",
    [("mp3", "wav"), ("wav", "flac"), ("mp4", "avi"), ("mp4", "mp3"), ("png", "jpg"), ("gif", "png"), ("mkv", "gif")],
)
def test_classic_routes(mocks, inp, out):
    ManageConversion(f"f.{inp}", out, inp)
    _only(mocks, "ClassicConverter")
    mocks["ClassicConverter"].assert_called_once_with(f"f.{inp}", out)


def test_attributes_are_kept(mocks):
    mc = ManageConversion("a.mp3", "wav", "mp3")
    assert (mc.input_file_name, mc.type_output_file, mc.type_input_file) == ("a.mp3", "wav", "mp3")


def test_real_instances_are_built(isolated_fs):
    """Without mocks the right concrete class is instantiated."""
    assert isinstance(ManageConversion("a.mp3", "wav", "mp3").converter, converter.ClassicConverter)
    assert isinstance(ManageConversion("a.zip", "7z", "zip").converter, converter.ArchiveConverter)
    assert isinstance(ManageConversion("a.svg", "pdf", "svg").converter, converter.VectorConverter)
    assert isinstance(ManageConversion("a.png", "svg (autotrace)", "png").converter, converter.ImageToVectorConverter)
