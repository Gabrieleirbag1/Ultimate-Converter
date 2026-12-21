"""Tests for spotify_downloader.SpotifyDownloader (docker/spotdl mocked)."""
import os
import subprocess
import zipfile
from unittest.mock import MagicMock

import pytest

import spotify_downloader as smod
from spotify_downloader import SpotifyDownloader
from tests.helpers import has_log


@pytest.fixture(autouse=True)
def creds(monkeypatch):
    monkeypatch.setattr(smod, "SPOTIFY_CLIENT_ID", "cid")
    monkeypatch.setattr(smod, "SPOTIFY_CLIENT_SECRET", "csecret")


@pytest.fixture(autouse=True)
def sleep(mocker):
    """No real wait between two spotdl attempts."""
    return mocker.patch.object(smod.time, "sleep")


@pytest.fixture
def out(tmp_path):
    d = tmp_path / "output"
    d.mkdir()
    return d


def _fake_run(files, stdout=b"", errors=""):
    """subprocess.run replacement that drops ``files`` in the --output dir
    and, like spotdl, writes the song ``errors`` to the --save-errors file."""

    def run(cmd, **kw):
        target = cmd[cmd.index("--output") + 1]
        for name, data in files.items():
            with open(os.path.join(target, name), "wb") as f:
                f.write(data)
        with open(cmd[cmd.index("--save-errors") + 1], "a") as f:
            f.write(errors)
        return MagicMock(stdout=stdout, returncode=0)

    return run


def _runs(*steps):
    """subprocess.run replacement playing one step per call: a _fake_run or an exception."""
    steps = list(steps)

    def run(cmd, **kw):
        step = steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step(cmd, **kw)

    return run


def test_init(out):
    s = SpotifyDownloader("u", str(out), "mp3")
    assert (s.final_file_name, s.medias_list, s.media_title, s.unique_dir, s.bitrate) == ("", [], "", "", "320k")


@pytest.mark.parametrize(
    "url,kind",
    [
        ("https://open.spotify.com/track/1", "track"),
        ("https://open.spotify.com/intl-fr/track/1?si=x", "track"),
        ("https://open.spotify.com/album/1", "album"),
        ("https://open.spotify.com/playlist/1", "playlist"),
    ],
)
def test_check_spotify_type(out, url, kind):
    s = SpotifyDownloader(url, str(out), "mp3")
    s.check_spotify_type()
    assert s.type == kind


@pytest.mark.parametrize("url", ["https://open.spotify.com/artist/1", "https://open.spotify.com/show/1", "https://open.spotify.com/"])
def test_check_spotify_type_unsupported(out, url):
    with pytest.raises(ValueError, match="Unsupported Spotify URL type"):
        SpotifyDownloader(url, str(out), "mp3").check_spotify_type()


def test_create_and_remove_unique_directory(out):
    s = SpotifyDownloader("u", str(out), "mp3")
    s.create_unique_directory()
    assert os.path.isdir(s.unique_dir)
    assert os.path.dirname(s.unique_dir) == str(out)
    s.remove_unique_directory()
    assert not os.path.exists(s.unique_dir)


def test_remove_non_empty_directory_is_silent(out):
    s = SpotifyDownloader("u", str(out), "mp3")
    s.create_unique_directory()
    open(os.path.join(s.unique_dir, "f"), "w").close()
    s.remove_unique_directory()
    assert os.path.isdir(s.unique_dir)


def test_command_line(out, mocker, isolated_fs):
    run = mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"Song.mp3": b"x"}))
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3")
    s.download()
    cmd = run.call_args.args[0]
    script_dir = os.path.dirname(os.path.realpath(smod.__file__))
    assert cmd[:8] == ["docker", "run", "--rm", "-v", f"{script_dir}:{script_dir}", "-w", script_dir, "spotdl"]
    assert cmd[8:10] == ["download", "https://open.spotify.com/track/1"]
    assert cmd[cmd.index("--output") + 1] == s.unique_dir
    assert cmd[cmd.index("--bitrate") + 1] == "320k"
    assert cmd[cmd.index("--format") + 1] == "mp3"
    assert cmd[cmd.index("--client-id") + 1] == "cid"
    assert cmd[cmd.index("--client-secret") + 1] == "csecret"
    assert "--use-official-api" in cmd, "credentials are ignored without it"
    assert cmd[cmd.index("--save-errors") + 1] == s.unique_dir + ".errors"
    assert run.call_args.kwargs == {"check": True, "capture_output": True, "text": False}


def test_track_mp3_no_conversion(out, mocker):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"Artist - Song.mp3": b"x"}))
    conv = mocker.patch.object(smod, "ClassicConverter")
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3")
    s.download()
    assert s.final_file_name == os.path.join(str(out), "Artist - Song.mp3")
    assert os.path.isfile(s.final_file_name)
    assert not os.path.exists(s.unique_dir), "temporary directory removed"
    conv.assert_not_called()


def test_track_name_collision_in_output(out, mocker):
    (out / "Song.mp3").write_bytes(b"old")
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"Song.mp3": b"new"}))
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3")
    s.download()
    assert s.final_file_name == os.path.join(str(out), "Song_1.mp3")
    assert (out / "Song.mp3").read_bytes() == b"old"


def test_track_converted_to_requested_format(out, mocker):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"Song.mp3": b"x"}))
    conv = mocker.patch.object(smod, "ClassicConverter")
    conv.return_value.convert.return_value = True
    conv.return_value.output_file = "/out/Song_converted.flac"
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "flac")
    s.download()
    src = os.path.join(str(out), "Song.mp3")
    conv.assert_called_once_with(src, "flac")
    assert not os.path.exists(src)
    assert s.final_file_name == "/out/Song_converted.flac"


def test_track_with_no_file_logs_error(out, mocker, logs):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({}))
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3")
    with pytest.raises(FileNotFoundError, match="did not produce any file"):
        s.download()
    assert has_log(logs(), "ERROR", "No files found")
    assert not os.path.exists(s.unique_dir)


def test_album_with_no_file_raises(out, mocker):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({}, b"Found 0 songs in X ("))
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    with pytest.raises(FileNotFoundError):
        s.download()
    assert list(out.iterdir()) == []


@pytest.mark.parametrize("cid,secret", [(None, "s"), ("c", None), ("", "")])
def test_missing_credentials_raise_before_docker(out, mocker, monkeypatch, cid, secret):
    monkeypatch.setattr(smod, "SPOTIFY_CLIENT_ID", cid)
    monkeypatch.setattr(smod, "SPOTIFY_CLIENT_SECRET", secret)
    run = mocker.patch.object(smod.subprocess, "run")
    with pytest.raises(ValueError, match="Spotify credentials are missing"):
        SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3").download()
    run.assert_not_called()
    assert list(out.iterdir()) == []


def test_album_is_zipped_with_parsed_title(out, mocker):
    stdout = b"Processing...\nFound 2 songs in My Album (Album)\nDone"
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"a.mp3": b"A", "b.mp3": b"B"}, stdout))
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    s.download()
    assert s.media_title == "My Album"
    assert s.final_file_name == os.path.join(str(out), "My Album.zip")
    with zipfile.ZipFile(s.final_file_name) as zf:
        assert sorted(zf.namelist()) == ["a.mp3", "b.mp3"]
    assert not os.path.exists(s.unique_dir), "temp dir removed once emptied"


def test_playlist_title_fallback_to_dir_name(out, mocker, logs):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"a.mp3": b"A"}, b"no title here"))
    s = SpotifyDownloader("https://open.spotify.com/playlist/1", str(out), "mp3")
    s.download()
    assert s.media_title == os.path.basename(s.unique_dir)
    assert has_log(logs(), "ERROR", "Could not determine the album/playlist title")


def test_album_title_with_forbidden_chars(out, mocker):
    stdout = b"Found 1 songs in AC/DC: Live? (Album)"
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"a.mp3": b"A"}, stdout))
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    s.download()
    assert os.path.basename(s.final_file_name) == "AC_DC_ Live_.zip"


def test_album_tracks_converted_when_format_differs(out, mocker):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"a.mp3": b"A"}, b"Found 1 songs in X ("))
    conv = mocker.patch.object(SpotifyDownloader, "convert_file", side_effect=lambda p, e: p)
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    s.download()
    conv.assert_called_once_with(os.path.join(s.unique_dir, "a.mp3"), "mp3")


def test_called_process_error_is_logged_and_raised(out, mocker, logs):
    mocker.patch.object(
        smod.subprocess, "run",
        side_effect=subprocess.CalledProcessError(1, "docker", stderr="rate limited".encode()),
    )
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3")
    with pytest.raises(RuntimeError, match="spotdl failed"):
        s.download()
    lines = logs()
    assert has_log(lines, "ERROR", "Error during download")
    assert has_log(lines, "ERROR", "rate limited")
    assert list(out.iterdir()) == [], "temporary directory removed on failure"


def test_called_process_error_without_stderr(out, mocker, logs):
    mocker.patch.object(smod.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "docker"))
    with pytest.raises(RuntimeError):
        SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3").download()
    assert has_log(logs(), "ERROR", "No stderr output")


def test_invalid_utf8_output_is_tolerated(out, mocker):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"a.mp3": b"A"}, b"\xff\xfe Found 1 songs in T ("))
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    s.download()
    assert s.media_title == "T"


def test_unsupported_url_raises_before_docker(out, mocker):
    run = mocker.patch.object(smod.subprocess, "run")
    with pytest.raises(ValueError):
        SpotifyDownloader("https://open.spotify.com/artist/1", str(out), "mp3").download()
    run.assert_not_called()


class TestConvertFile:
    def test_same_extension_returns_path(self, out, mocker):
        conv = mocker.patch.object(smod, "ClassicConverter")
        assert SpotifyDownloader("u", str(out), "mp3").convert_file("/a.mp3", "mp3") == "/a.mp3"
        conv.assert_not_called()

    def test_failure_is_logged(self, out, mocker, logs):
        conv = mocker.patch.object(smod, "ClassicConverter")
        conv.return_value.convert.return_value = False
        conv.return_value.output_file = "/x.wav"
        with pytest.raises(RuntimeError, match="Could not convert missing.mp3 to wav"):
            SpotifyDownloader("u", str(out), "wav").convert_file("/missing.mp3", "mp3")
        assert has_log(logs(), "ERROR", "Error converting file")


def test_create_zip_for_album_uses_file_manager(out, mocker):
    fm = mocker.patch.object(smod, "FileManager")
    fm.return_value.zip_final_filename = "/out/T.zip"
    s = SpotifyDownloader("u", str(out), "mp3")
    s.media_title = "T|x"
    s.medias_list = ["/a.mp3"]
    s.create_zip_for_album_or_playlist()
    fm.assert_called_once_with(["/a.mp3"], str(out), "T_x")
    assert s.final_file_name == "/out/T.zip"


def test_create_zip_retries_after_unicode_error(out, mocker, tmp_path):
    good = tmp_path / "ok.mp3"
    good.write_bytes(b"x")
    fm = mocker.patch.object(smod, "FileManager")
    first, second = MagicMock(), MagicMock()
    first.make_archive.side_effect = UnicodeEncodeError("utf-8", "x", 0, 1, "bad")
    second.zip_final_filename = "/out/retry.zip"
    fm.side_effect = [first, second]
    s = SpotifyDownloader("u", str(out), "mp3")
    s.media_title = "T"
    s.medias_list = [str(good)]
    s.create_zip_for_album_or_playlist()
    assert fm.call_count == 2
    assert fm.call_args_list[1].args[0] == [str(good)]
    assert s.final_file_name == "/out/retry.zip"


def test_album_files_with_undecodable_names_are_renamed(out, mocker, logs):
    stdout = b"Found 1 songs in T ("

    def run(cmd, **kw):
        target = cmd[cmd.index("--output") + 1]
        with open(os.fsencode(target) + b"/bad\xff.mp3", "wb") as f:
            f.write(b"A")
        return MagicMock(stdout=stdout, returncode=0)

    mocker.patch.object(smod.subprocess, "run", side_effect=run)
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    s.download()
    with zipfile.ZipFile(s.final_file_name) as zf:
        assert zf.namelist() == ["bad_.mp3"]
    assert has_log(logs(), "WARNING", "Renamed file with problematic characters")


def test_create_zip_retry_renames_unencodable_paths(out, mocker, tmp_path, logs):
    bad = os.fsdecode(os.fsencode(str(tmp_path)) + b"/t\xff.mp3")
    with open(os.fsencode(bad), "wb") as f:
        f.write(b"x")
    fm = mocker.patch.object(smod, "FileManager")
    first, second = MagicMock(), MagicMock()
    first.make_archive.side_effect = UnicodeEncodeError("utf-8", "x", 0, 1, "bad")
    fm.side_effect = [first, second]
    s = SpotifyDownloader("u", str(out), "mp3")
    s.media_title = "T"
    s.medias_list = [bad]
    s.create_zip_for_album_or_playlist()
    renamed = str(tmp_path / "t_.mp3")
    assert fm.call_args_list[1].args[0] == [renamed]
    assert os.path.exists(renamed)
    assert has_log(logs(), "WARNING", "Renamed file for zip")


class TestProgress:
    def test_watcher_counts_downloaded_songs(self, out, job):
        s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
        s.check_spotify_type()
        s.create_unique_directory()
        for name in ("a.mp3", "b.mp3", "cover.jpg"):
            open(os.path.join(s.unique_dir, name), "wb").close()
        assert s.count_downloaded_songs() == 2
        stop = s.watch_downloaded_songs(interval=0.01)
        try:
            for _ in range(500):
                if job.detail:
                    break
                stop.wait(0.01)
        finally:
            stop.set()
        assert job.detail == "2 songs downloaded"

    def test_watcher_singular(self, out, job):
        s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
        s.check_spotify_type()
        s.create_unique_directory()
        open(os.path.join(s.unique_dir, "a.mp3"), "wb").close()
        stop = s.watch_downloaded_songs(interval=0.01)
        try:
            for _ in range(500):
                if job.detail:
                    break
                stop.wait(0.01)
        finally:
            stop.set()
        assert job.detail == "1 song downloaded"

    def test_count_without_directory(self, out):
        s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
        s.unique_dir = str(out / "missing")
        assert s.count_downloaded_songs() == 0

    @pytest.mark.parametrize("url", ["https://open.spotify.com/track/1", "https://open.spotify.com/album/1"])
    def test_no_watcher_for_tracks_or_outside_of_a_job(self, out, mocker, url, request):
        if "album" not in url:
            request.getfixturevalue("job")
        thread = mocker.patch.object(smod.threading, "Thread")
        s = SpotifyDownloader(url, str(out), "mp3")
        s.check_spotify_type()
        assert not s.watch_downloaded_songs().is_set()
        thread.assert_not_called()

    def test_download_reports_stage_and_stops_watcher(self, out, mocker, job):
        mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"Song.mp3": b"x"}))
        SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3").download()
        assert job.stage == "Downloading"


BOT_CHECK = "2026-12-21-14-44-03\nAudioProviderError: YT-DLP download error - https://music.youtube.com/watch?v=x\n"


def test_song_error_retries_and_gets_missing_song(out, mocker, sleep, logs):
    stdout = b"Found 2 songs in My Album (Album)"
    run = mocker.patch.object(smod.subprocess, "run", side_effect=_runs(
        _fake_run({"a.mp3": b"A"}, stdout, errors=BOT_CHECK),
        _fake_run({"b.mp3": b"B"}, stdout),
    ))
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    s.download()
    assert run.call_count == 2
    sleep.assert_called_once_with(smod.SPOTDL_RETRY_DELAY)
    lines = logs()
    assert has_log(lines, "WARNING", "spotdl attempt 1/3 failed")
    assert has_log(lines, "WARNING", "retrying in 15s: AudioProviderError")
    with zipfile.ZipFile(s.final_file_name) as zf:
        assert sorted(zf.namelist()) == ["a.mp3", "b.mp3"]
    assert not os.path.exists(s.errors_file), "errors file removed"


def test_process_error_is_retried(out, mocker, sleep):
    run = mocker.patch.object(smod.subprocess, "run", side_effect=_runs(
        subprocess.CalledProcessError(1, "docker"),
        _fake_run({"Song.mp3": b"x"}),
    ))
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3")
    s.download()
    assert run.call_count == 2
    assert s.final_file_name == os.path.join(str(out), "Song.mp3")


def test_process_error_raised_after_last_attempt(out, mocker, sleep):
    run = mocker.patch.object(smod.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "docker"))
    with pytest.raises(RuntimeError, match="spotdl failed"):
        SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3").download()
    assert run.call_count == smod.SPOTDL_ATTEMPTS
    assert sleep.call_count == smod.SPOTDL_ATTEMPTS - 1
    assert list(out.iterdir()) == []


def test_song_errors_on_every_attempt_keep_partial_album(out, mocker, logs):
    stdout = b"Found 2 songs in My Album (Album)"
    run = mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({"a.mp3": b"A"}, stdout, errors=BOT_CHECK))
    s = SpotifyDownloader("https://open.spotify.com/album/1", str(out), "mp3")
    s.download()
    assert run.call_count == smod.SPOTDL_ATTEMPTS
    assert has_log(logs(), "WARNING", "could not download every song")
    with zipfile.ZipFile(s.final_file_name) as zf:
        assert zf.namelist() == ["a.mp3"]
    assert sorted(os.listdir(out)) == ["My Album.zip"]


def test_track_song_error_on_every_attempt_raises(out, mocker):
    mocker.patch.object(smod.subprocess, "run", side_effect=_fake_run({}, errors=BOT_CHECK))
    s = SpotifyDownloader("https://open.spotify.com/track/1", str(out), "mp3")
    with pytest.raises(FileNotFoundError, match="did not produce any file"):
        s.download()
    assert list(out.iterdir()) == []
