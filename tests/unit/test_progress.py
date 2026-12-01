"""Tests for progress: jobs, report() and the ffmpeg / yt-dlp progress helpers."""
import io
import time
from unittest.mock import MagicMock

import ffmpeg
import pytest

import progress
from progress import Job, UserError
from tests.helpers import has_log


# --------------------------------------------------------------------------- #
# Job
# --------------------------------------------------------------------------- #
def test_new_job_is_running_with_unknown_progress():
    job = Job()
    state = job.to_dict()
    assert state == {"id": job.id, "status": "running", "stage": "Starting", "percent": None, "detail": "", "error": None}


def test_update_fraction_is_clamped_and_rounded():
    job = Job()
    job.update("Converting", 0.12345)
    assert (job.stage, job.percent) == ("Converting", 12.3)
    job.update(fraction=7)
    assert job.percent == 100.0
    job.update(fraction=-1)
    assert job.percent == 0.0


def test_new_stage_without_fraction_is_indeterminate_and_clears_detail():
    job = Job()
    job.update("Downloading", 0.5, "1/2")
    job.update("Converting")
    assert (job.percent, job.detail) == (None, "")


def test_same_stage_keeps_detail():
    job = Job()
    job.update("Converting", detail="2/3")
    job.update("Converting", 0.5)
    assert (job.percent, job.detail) == (50.0, "2/3")


def test_finish_and_fail():
    done, failed = Job(), Job()
    done.finish("token")
    failed.fail("boom")
    assert (done.status, done.percent, done.result, done.stage) == ("done", 100.0, "token", "Done")
    assert (failed.status, failed.error) == ("error", "boom")
    assert done.wait(0) and failed.wait(0)


def test_report_outside_of_a_job_is_a_no_op():
    assert progress.current() is None
    progress.report("Converting", 0.5)


def test_report_updates_current_job(job):
    progress.report("Converting", 0.25, "1/4")
    assert (job.stage, job.percent, job.detail) == ("Converting", 25.0, "1/4")


# --------------------------------------------------------------------------- #
# start_job / get_job
# --------------------------------------------------------------------------- #
def test_start_job_runs_target_in_a_job():
    seen = {}

    def target(a, b=0):
        seen["job"] = progress.current()
        progress.report("Working", 0.5)
        return a + b

    job = progress.start_job(target, 1, b=2)
    assert job.wait(5)
    assert (job.status, job.result) == ("done", 3)
    assert seen["job"] is job
    assert progress.get_job(job.id) is job
    assert progress.current() is None


def test_user_error_message_is_kept():
    def target():
        raise UserError("File type not allowed.")

    job = progress.start_job(target)
    assert job.wait(5)
    assert job.to_dict()["error"] == "File type not allowed."


def test_unexpected_error_is_logged_and_hidden(logs):
    def target():
        raise RuntimeError("secret path /srv/x")

    job = progress.start_job(target)
    assert job.wait(5)
    assert job.status == "error"
    assert "secret" not in job.error
    assert has_log(logs(), "ERROR", "secret path /srv/x")


def test_get_unknown_job():
    assert progress.get_job("nope") is None


def test_old_finished_jobs_are_forgotten(monkeypatch):
    old_done, old_running = Job(), Job()
    old_done.finish()
    for j in (old_done, old_running):
        j.updated_at = time.time() - progress.JOB_TTL - 1
        progress._jobs[j.id] = j
    new = progress.start_job(lambda: None)
    new.wait(5)
    assert progress.get_job(old_done.id) is None
    assert progress.get_job(old_running.id) is old_running
    del progress._jobs[old_running.id]


# --------------------------------------------------------------------------- #
# ffmpeg
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "line,duration,expected",
    [
        ("out_time_us=500000\n", 2.0, 0.25),
        ("out_time_ms=1000000", 2.0, 0.5),
        ("out_time_us=9000000", 2.0, 1.0),
        ("out_time_us=N/A", 2.0, None),
        ("out_time_us=500000", None, None),
        ("progress=end", None, 1.0),
        ("progress=continue", 2.0, None),
        ("frame=12", 2.0, None),
    ],
)
def test_parse_ffmpeg_progress(line, duration, expected):
    assert progress.parse_ffmpeg_progress(line, duration) == expected


def test_probe_duration(mocker):
    mocker.patch.object(progress.ffmpeg, "probe", return_value={"format": {"duration": "12.5"}})
    assert progress.probe_duration("a.mp4") == 12.5


@pytest.mark.parametrize(
    "probe", [{"format": {}}, {"format": {"duration": "0"}}, ffmpeg.Error("ffprobe", b"", b"bad")]
)
def test_probe_duration_unknown(mocker, probe):
    if isinstance(probe, Exception):
        mocker.patch.object(progress.ffmpeg, "probe", side_effect=probe)
    else:
        mocker.patch.object(progress.ffmpeg, "probe", return_value=probe)
    assert progress.probe_duration("a.png") is None


def test_run_ffmpeg_outside_of_a_job_is_a_plain_run():
    stream = MagicMock()
    progress.run_ffmpeg(stream, "a.mp4")
    stream.run.assert_called_once_with(capture_stdout=True, capture_stderr=True)
    stream.global_args.assert_not_called()


class FakePopen:
    def __init__(self, stdout: bytes, stderr: bytes = b"", returncode: int = 0):
        self.stdout = io.BytesIO(stdout)
        self.stderr = io.BytesIO(stderr)
        self.returncode = returncode

    def wait(self):
        return self.returncode


def test_run_ffmpeg_in_a_job_reports_progress(job, mocker):
    mocker.patch.object(progress, "probe_duration", return_value=4.0)
    popen = mocker.patch.object(
        progress.subprocess, "Popen",
        return_value=FakePopen(b"frame=1\nout_time_us=1000000\nout_time_us=2000000\nprogress=end\n"),
    )
    spy = mocker.spy(job, "update")
    stream = MagicMock()
    stream.global_args.return_value.compile.return_value = ["ffmpeg", "-i", "a.mp4", "b.mp3"]

    job.update("Converting")
    progress.run_ffmpeg(stream, "a.mp4")

    stream.global_args.assert_called_once_with("-progress", "pipe:1", "-nostats")
    assert popen.call_args.args[0] == ["ffmpeg", "-i", "a.mp4", "b.mp3"]
    fractions = [c.args[1] for c in spy.call_args_list if len(c.args) > 1]
    assert fractions == [0, 0.25, 0.5, 1.0]
    stream.run.assert_not_called()


def test_run_ffmpeg_in_a_job_without_duration_is_indeterminate(job, mocker):
    mocker.patch.object(progress, "probe_duration", return_value=None)
    mocker.patch.object(progress.subprocess, "Popen", return_value=FakePopen(b"out_time_us=1000\n"))
    job.update("Converting")
    progress.run_ffmpeg(MagicMock(), "a.png")
    assert job.percent is None


def test_run_ffmpeg_in_a_job_raises_ffmpeg_error_with_stderr(job, mocker):
    mocker.patch.object(progress, "probe_duration", return_value=1.0)
    mocker.patch.object(progress.subprocess, "Popen", return_value=FakePopen(b"", b"Invalid data", 1))
    with pytest.raises(ffmpeg.Error) as e:
        progress.run_ffmpeg(MagicMock(), "a.mp4")
    assert e.value.stderr == b"Invalid data"


# --------------------------------------------------------------------------- #
# yt-dlp
# --------------------------------------------------------------------------- #
def _status(downloaded=50, total=100, **info):
    return {"status": "downloading", "downloaded_bytes": downloaded, "total_bytes": total, "info_dict": info}


def test_download_fraction_single_file():
    assert progress.download_fraction(_status(25, 100)) == 0.25


def test_download_fraction_uses_estimate():
    status = {"status": "downloading", "downloaded_bytes": 10, "total_bytes_estimate": 40}
    assert progress.download_fraction(status) == 0.25


def test_download_fraction_unknown_total():
    assert progress.download_fraction({"status": "downloading", "downloaded_bytes": 10}) is None


def test_download_fraction_finished():
    assert progress.download_fraction({"status": "finished"}) == 1.0


def test_download_fraction_never_exceeds_one():
    assert progress.download_fraction(_status(150, 100)) == 1.0


def test_download_fraction_video_then_audio_weighted_by_size():
    formats = [{"format_id": "137", "filesize": 300}, {"format_id": "140", "filesize_approx": 100}]
    assert progress.download_fraction(_status(150, 300, format_id="137", requested_formats=formats)) == 0.375
    assert progress.download_fraction(_status(50, 100, format_id="140", requested_formats=formats)) == 0.875


def test_download_fraction_video_then_audio_without_sizes():
    formats = [{"format_id": "137"}, {"format_id": "140"}]
    assert progress.download_fraction(_status(50, 100, format_id="140", requested_formats=formats)) == 0.75


def test_download_fraction_merged_format_not_in_parts():
    formats = [{"format_id": "137"}, {"format_id": "140"}]
    assert progress.download_fraction(_status(50, 100, format_id="137+140", requested_formats=formats)) == 0.5


@pytest.mark.parametrize(
    "info,expected",
    [({"playlist_index": 2, "n_entries": 5}, "2/5"), ({"playlist_index": 1, "n_entries": 1}, ""), ({}, "")],
)
def test_entry_detail(info, expected):
    assert progress.entry_detail(info) == expected


def test_yt_dlp_progress_hook(job):
    progress.yt_dlp_progress_hook(_status(30, 120, playlist_index=1, n_entries=3))
    assert (job.stage, job.percent, job.detail) == ("Downloading", 25.0, "1/3")


def test_yt_dlp_progress_hook_ignores_errors(job):
    progress.yt_dlp_progress_hook({"status": "error"})
    assert job.stage == "Starting"


@pytest.mark.parametrize("pp,status,stage", [
    ("Merger", "started", "Merging video and audio"),
    ("FFmpegMerger", "started", "Merging video and audio"),
    ("Merger", "finished", "Starting"),
    ("FFmpegMetadata", "started", "Starting"),
])
def test_yt_dlp_postprocessor_hook(job, pp, status, stage):
    progress.yt_dlp_postprocessor_hook({"status": status, "postprocessor": pp})
    assert job.stage == stage
