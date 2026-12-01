"""Tests for src/utils.py: secrets parsing and format constants."""
import pytest

import utils


@pytest.fixture
def secrets_dir(tmp_path, monkeypatch):
    d = tmp_path / "secrets"
    d.mkdir()
    monkeypatch.setattr(utils, "SECRETS_PATH", str(d))
    return d


class TestReadSecretFile:
    def test_missing_file_returns_empty_dict(self, secrets_dir):
        assert utils.read_secret_file("nope.secret") == {}

    def test_directory_instead_of_file_returns_empty_dict(self, secrets_dir):
        (secrets_dir / "adir").mkdir()
        assert utils.read_secret_file("adir") == {}

    def test_empty_file(self, secrets_dir):
        (secrets_dir / "e.secret").write_text("")
        assert utils.read_secret_file("e.secret") == {}

    def test_parses_key_values(self, secrets_dir):
        (secrets_dir / "s.secret").write_text("CLIENT_ID=abc\nCLIENT_SECRET=def\n")
        assert utils.read_secret_file("s.secret") == {"CLIENT_ID": "abc", "CLIENT_SECRET": "def"}

    def test_ignores_comments_blank_lines_and_lines_without_equal(self, secrets_dir):
        (secrets_dir / "s.secret").write_text(
            "# a comment\n\n   \nNOT_A_PAIR\n  # indented comment\nKEY=value\n"
        )
        assert utils.read_secret_file("s.secret") == {"KEY": "value"}

    def test_strips_whitespace_around_key_and_value(self, secrets_dir):
        (secrets_dir / "s.secret").write_text("  USERNAME   =   bob  \n")
        assert utils.read_secret_file("s.secret") == {"USERNAME": "bob"}

    def test_value_may_contain_equal_sign(self, secrets_dir):
        (secrets_dir / "s.secret").write_text("TOKEN=a=b==c\n")
        assert utils.read_secret_file("s.secret") == {"TOKEN": "a=b==c"}

    def test_empty_value_is_kept_as_empty_string(self, secrets_dir):
        # install.sh writes "USERNAME=" with an empty value
        (secrets_dir / "s.secret").write_text("USERNAME=\n")
        assert utils.read_secret_file("s.secret") == {"USERNAME": ""}

    def test_last_duplicate_key_wins(self, secrets_dir):
        (secrets_dir / "s.secret").write_text("K=1\nK=2\n")
        assert utils.read_secret_file("s.secret") == {"K": "2"}


class TestFormatConstants:
    @pytest.mark.parametrize("name", ["AUDIO", "VIDEO", "IMAGE", "VECTOR", "ARCHIVE"])
    def test_no_duplicates_inside_a_family(self, name):
        values = getattr(utils, name)
        assert len(values) == len(set(values)), f"duplicates in {name}"

    @pytest.mark.parametrize("name", ["AUDIO", "VIDEO", "IMAGE", "VECTOR", "ARCHIVE"])
    def test_extensions_are_lowercase_without_dot(self, name):
        for ext in getattr(utils, name):
            assert ext == ext.lower()
            assert not ext.startswith(".")
            assert ext.strip() == ext

    def test_allowed_extensions_is_concatenation_of_families(self):
        assert utils.ALLOWED_EXTENSIONS == (
            utils.AUDIO + utils.VIDEO + utils.IMAGE + utils.VECTOR + utils.ARCHIVE
        )

    def test_families_do_not_overlap(self):
        families = [utils.AUDIO, utils.VIDEO, utils.IMAGE, utils.VECTOR, utils.ARCHIVE]
        seen = set()
        for fam in families:
            assert not (seen & set(fam)), f"overlap: {seen & set(fam)}"
            seen |= set(fam)

    def test_formats_keys(self):
        assert set(utils.FORMATS) == {"audio", "video", "image", "vector", "archive"}

    def test_formats_map_to_families(self):
        assert utils.FORMATS["audio"] == utils.AUDIO
        assert utils.FORMATS["video"] == utils.VIDEO
        assert utils.FORMATS["image"] == utils.IMAGE
        assert utils.FORMATS["archive"] == utils.ARCHIVE

    def test_vector_formats_include_vector_and_autotrace_outputs(self):
        vector = set(utils.FORMATS["vector"])
        assert set(utils.VECTOR) <= vector
        assert set(utils.AUTOTRACE_VECTOR) <= vector

    def test_autotrace_color_counts(self):
        assert utils.AUTOTRACE_VECTOR["mif"] == 256
        assert utils.AUTOTRACE_VECTOR["fig"] == 2
        assert all(isinstance(v, int) and v >= 0 for v in utils.AUTOTRACE_VECTOR.values())

    def test_double_extension_archives_are_present(self):
        for ext in ("tar.gz", "tar.bz2", "tar.xz", "tar.lzma"):
            assert ext in utils.ARCHIVE

    def test_secrets_path_points_inside_src(self):
        import os

        assert os.path.basename(utils.SECRETS_PATH) == "secrets"
        assert os.path.dirname(utils.SECRETS_PATH) == os.path.dirname(utils.__file__)
