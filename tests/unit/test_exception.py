"""Tests for src/exception.py."""
import pytest

from exception import ConvertError, DbError


@pytest.mark.parametrize("exc", [ConvertError, DbError])
def test_custom_exceptions_are_exceptions(exc):
    assert issubclass(exc, Exception)
    with pytest.raises(exc, match="boom"):
        raise exc("boom")


def test_exceptions_are_distinct():
    assert not issubclass(ConvertError, DbError)
    assert not issubclass(DbError, ConvertError)
