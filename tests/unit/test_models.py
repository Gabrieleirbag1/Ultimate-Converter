"""Tests for src/models.py (SQLAlchemy models) on an in-memory SQLite DB."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from models import DownloadToken, Media


def _media(**kw):
    data = dict(filename="a.mp3", filetype="mp3", filepath="/tmp/a.mp3", filesize=10)
    data.update(kw)
    return Media(**data)


def test_media_repr():
    assert repr(_media(filename="song.mp3")) == "<Media song.mp3>"


def test_token_repr():
    assert repr(DownloadToken(token="abc", filename="x", expires_at=datetime.now())) == "<DownloadToken abc>"


def test_media_roundtrip(db_session):
    db_session.add(_media())
    db_session.commit()
    m = Media.query.one()
    assert (m.filename, m.filetype, m.filepath, m.filesize) == ("a.mp3", "mp3", "/tmp/a.mp3", 10)
    assert m.id is not None


def test_media_filename_is_unique(db_session):
    db_session.add(_media())
    db_session.commit()
    db_session.add(_media(filepath="/other"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize("column", ["filename", "filetype", "filepath", "filesize"])
def test_media_columns_are_not_nullable(db_session, column):
    db_session.add(_media(**{column: None}))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_token_is_unique(db_session):
    db_session.add(_media())
    exp = datetime.now() + timedelta(hours=1)
    db_session.add(DownloadToken(token="t1", filename="a.mp3", expires_at=exp))
    db_session.commit()
    db_session.add(DownloadToken(token="t1", filename="a.mp3", expires_at=exp))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize("column", ["token", "filename", "expires_at"])
def test_token_columns_are_not_nullable(db_session, column):
    db_session.add(_media())
    db_session.commit()
    data = dict(token="t", filename="a.mp3", expires_at=datetime.now())
    data[column] = None
    db_session.add(DownloadToken(**data))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_token_column_length_fits_uuid():
    assert DownloadToken.__table__.c.token.type.length == 36


def test_relationship_both_directions(db_session):
    m = _media()
    db_session.add(m)
    db_session.commit()
    t1 = DownloadToken(token="t1", filename=m.filename, expires_at=datetime.now())
    t2 = DownloadToken(token="t2", filename=m.filename, expires_at=datetime.now())
    db_session.add_all([t1, t2])
    db_session.commit()
    assert t1.media is m
    assert {t.token for t in m.download_tokens} == {"t1", "t2"}


def test_deleting_media_cascades_to_tokens(db_session):
    m = _media()
    db_session.add(m)
    db_session.commit()
    db_session.add(DownloadToken(token="t1", filename=m.filename, expires_at=datetime.now()))
    db_session.commit()
    db_session.delete(m)
    db_session.commit()
    assert DownloadToken.query.count() == 0
    assert Media.query.count() == 0


def test_removing_token_from_media_deletes_orphan(db_session):
    m = _media()
    db_session.add(m)
    db_session.commit()
    t = DownloadToken(token="t1", filename=m.filename, expires_at=datetime.now())
    db_session.add(t)
    db_session.commit()
    m.download_tokens.remove(t)
    db_session.commit()
    assert DownloadToken.query.count() == 0
