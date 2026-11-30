"""Scheduler, expired-file cleanup and app bootstrap."""
from datetime import timedelta

import pytest

import app as app_module
from db import db
from models import DownloadToken, Media
from tests.helpers import has_log


def test_start_scheduler(mocker):
    sched_cls = mocker.patch.object(app_module, "BackgroundScheduler")
    sched_cls.return_value.running = False
    app_module.start_scheduler()
    sched_cls.return_value.add_job.assert_called_once_with(
        func=app_module.auto_remove_output_file, trigger="interval", minutes=5
    )
    sched_cls.return_value.start.assert_called_once_with()


def test_start_scheduler_already_running(mocker):
    sched_cls = mocker.patch.object(app_module, "BackgroundScheduler")
    sched_cls.return_value.running = True
    app_module.start_scheduler()
    sched_cls.return_value.add_job.assert_not_called()
    sched_cls.return_value.start.assert_not_called()


def test_cleanup_removes_expired_files_tokens_and_media(flask_app, make_media, make_token, isolated_fs, logs):
    old = make_media("old.mp3")
    fresh = make_media("fresh.mp3")
    make_token(old, expires_delta=timedelta(minutes=-1))
    make_token(fresh, expires_delta=timedelta(minutes=30))
    app_module.auto_remove_output_file()
    db.session.expire_all()
    assert not (isolated_fs.output / "old.mp3").exists()
    assert (isolated_fs.output / "fresh.mp3").exists()
    assert [m.filename for m in Media.query.all()] == ["fresh.mp3"]
    assert [t.filename for t in DownloadToken.query.all()] == ["fresh.mp3"]
    assert has_log(logs(), "INFO", "Removed 1 expired files.")


def test_cleanup_with_nothing_expired(flask_app, make_media, make_token, logs):
    make_token(make_media("a.mp3"))
    app_module.auto_remove_output_file()
    assert Media.query.count() == 1
    assert has_log(logs(), "INFO", "Removed 0 expired files.")


def test_cleanup_file_already_gone(flask_app, make_media, make_token, isolated_fs):
    m = make_media("gone.mp3")
    make_token(m, expires_delta=timedelta(minutes=-1))
    (isolated_fs.output / "gone.mp3").unlink()
    app_module.auto_remove_output_file()
    assert Media.query.count() == 0
    assert DownloadToken.query.count() == 0


def test_cleanup_directory_instead_of_file(flask_app, make_media, make_token, isolated_fs, logs):
    (isolated_fs.output / "adir").mkdir()
    m = make_media("adir", content=None)
    make_token(m, expires_delta=timedelta(minutes=-1))
    app_module.auto_remove_output_file()
    assert has_log(logs(), "ERROR", "Error removing file")
    assert (isolated_fs.output / "adir").is_dir()
    assert DownloadToken.query.count() == 0


@pytest.mark.filterwarnings("ignore:DELETE statement on table:sqlalchemy.exc.SAWarning")
def test_cleanup_several_tokens_same_media(flask_app, make_media, make_token, isolated_fs):
    m = make_media("multi.mp3")
    make_token(m, expires_delta=timedelta(minutes=-10))
    make_token(m, expires_delta=timedelta(minutes=-5))
    app_module.auto_remove_output_file()
    assert Media.query.count() == 0
    assert DownloadToken.query.count() == 0


def test_cleanup_orphan_token(flask_app, db_session):
    from datetime import datetime

    db_session.add(DownloadToken(token="o", filename="nothing.mp3", expires_at=datetime.now() - timedelta(hours=2)))
    db_session.commit()
    app_module.auto_remove_output_file()
    assert DownloadToken.query.count() == 0


def test_main_creates_tables_and_starts_scheduler(flask_app, mocker):
    db.drop_all()
    start = mocker.patch.object(app_module, "start_scheduler")
    app_module.main()
    start.assert_called_once_with()
    from sqlalchemy import inspect

    tables = set(inspect(db.engine).get_table_names())
    assert {"media", "download_token"} <= tables
