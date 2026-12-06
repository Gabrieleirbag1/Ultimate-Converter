"""Real-time progress of the conversions and downloads shown on the website.

A long task (ffmpeg conversion, web download...) runs in a background thread as a
:class:`Job`. The code doing the work does not receive the job: it calls
:func:`report`, which updates the job of the current thread, or does nothing when
the code runs outside of a job (unit tests, synchronous form posts...).
The browser polls ``/progress/<job_id>/`` to draw the progress bar.

Jobs are kept in memory: the application runs a single gunicorn worker (see the Dockerfile).
"""
import subprocess
import threading
import time
from typing import Callable
from uuid import uuid4

import ffmpeg

from logs import log

JOB_TTL = 60 * 60  # Forget finished jobs after one hour

_jobs: dict[str, "Job"] = {}
_jobs_lock = threading.Lock()
_local = threading.local()


class Job:
    """State of a background task, as shown by the progress bar

    :param str id: Identifier given to the browser
    :param str status: ``running``, ``done`` or ``error``
    :param str stage: What is currently done (``Downloading``, ``Converting``...)
    :param float | None percent: Progress of the stage (0-100), None when unknown
    :param str detail: Extra information (``2/5``, speed...)
    :param result: Value returned by the task once done
    :param str | None error: Message shown to the user when the task failed
    :param list[str] warnings: Messages shown to the user once the task is done"""

    def __init__(self) -> None:
        self.id = str(uuid4())
        self.status = 'running'
        self.stage = 'Starting'
        self.percent: float | None = None
        self.detail = ''
        self.result = None
        self.error: str | None = None
        self.warnings: list[str] = []
        self.updated_at = time.time()
        self._lock = threading.Lock()
        self._finished = threading.Event()

    def update(self, stage: str | None = None, fraction: float | None = None, detail: str | None = None) -> None:
        """Update the progress of the job

        Giving a stage without fraction makes the progress unknown (indeterminate bar).

        :param str | None stage: New stage name
        :param float | None fraction: Progress of the stage, between 0 and 1
        :param str | None detail: Extra information, kept when None"""
        with self._lock:
            if stage is not None:
                if stage != self.stage:
                    self.detail = ''
                self.stage = stage
                self.percent = None
            if fraction is not None:
                self.percent = round(max(0.0, min(1.0, fraction)) * 100, 1)
            if detail is not None:
                self.detail = detail
            self.updated_at = time.time()

    def finish(self, result=None) -> None:
        with self._lock:
            self.status = 'done'
            self.stage = 'Done'
            self.percent = 100.0
            self.result = result
            self.updated_at = time.time()
        self._finished.set()

    def fail(self, message: str) -> None:
        with self._lock:
            self.status = 'error'
            self.error = message
            self.updated_at = time.time()
        self._finished.set()

    def warn(self, message: str) -> None:
        with self._lock:
            self.warnings.append(message)

    def pop_warnings(self) -> list[str]:
        """Return the warnings and forget them, so that they are shown only once"""
        with self._lock:
            warnings, self.warnings = self.warnings, []
            return warnings

    def wait(self, timeout: float | None = None) -> bool:
        """Block until the job is finished (used by the tests)"""
        return self._finished.wait(timeout)

    def to_dict(self) -> dict:
        with self._lock:
            return {
                'id': self.id,
                'status': self.status,
                'stage': self.stage,
                'percent': self.percent,
                'detail': self.detail,
                'error': self.error,
            }


class UserError(Exception):
    """Error whose message can be shown as is to the user"""


def current() -> Job | None:
    """Return the job run by the current thread, if any"""
    return getattr(_local, 'job', None)


def report(stage: str | None = None, fraction: float | None = None, detail: str | None = None) -> None:
    """Update the progress of the current job (no-op outside of a job)"""
    job = current()
    if job is not None:
        job.update(stage, fraction, detail)


def warn(message: str) -> bool:
    """Add a warning to the current job

    :return: False when the code runs outside of a job
    :rtype: bool"""
    job = current()
    if job is None:
        return False
    job.warn(message)
    return True


def get_job(job_id: str) -> Job | None:
    with _jobs_lock:
        return _jobs.get(job_id)


def _forget_old_jobs() -> None:
    limit = time.time() - JOB_TTL
    with _jobs_lock:
        for job_id in [j.id for j in _jobs.values() if j.status != 'running' and j.updated_at < limit]:
            del _jobs[job_id]


def start_job(target: Callable, *args, **kwargs) -> Job:
    """Run ``target(*args, **kwargs)`` in a background thread, tracked by a new job

    A :class:`UserError` raised by the target is shown to the user, any other
    exception is logged and replaced by a generic message.

    :return: The job tracking the task
    :rtype: Job"""
    _forget_old_jobs()
    job = Job()
    with _jobs_lock:
        _jobs[job.id] = job

    def run():
        _local.job = job
        try:
            job.finish(target(*args, **kwargs))
        except UserError as e:
            job.fail(str(e))
        except Exception as e:
            log(f"Job {job.id} failed: {e}", "ERROR")
            job.fail('An unexpected error occurred. Please try again.')
        finally:
            _local.job = None

    threading.Thread(target=run, name=f"job-{job.id}", daemon=True).start()
    return job


# --------------------------------------------------------------------------- #
# Helpers for the code doing the work
# --------------------------------------------------------------------------- #
def probe_duration(input_file: str) -> float | None:
    """Duration of a media in seconds, None when it has none (pictures) or cannot be read"""
    try:
        duration = float(ffmpeg.probe(input_file)['format']['duration'])
    except Exception:
        return None
    return duration if duration > 0 else None


def parse_ffmpeg_progress(line: str, duration: float | None) -> float | None:
    """Turn a line of ``ffmpeg -progress`` output into a fraction of the media duration

    :param str line: Line such as ``out_time_us=1500000`` or ``progress=end``
    :param float | None duration: Duration of the input in seconds
    :return: Fraction done, or None when the line says nothing about it"""
    key, _, value = line.strip().partition('=')
    if key == 'progress' and value == 'end':
        return 1.0
    # out_time_ms is (historically) in microseconds too
    if key in ('out_time_us', 'out_time_ms') and duration:
        try:
            return min(1.0, int(value) / 1_000_000 / duration)
        except ValueError:
            return None
    return None


def run_ffmpeg(stream, input_file: str) -> None:
    """Run an ffmpeg-python output stream

    Outside of a job, it is a plain ``stream.run``. Inside a job, ffmpeg writes its
    progress on stdout, which is turned into the progress of the job.

    :param stream: ffmpeg-python output stream
    :param str input_file: Input of the conversion, probed for its duration
    :raises ffmpeg.Error: If ffmpeg fails"""
    if current() is None:
        stream.run(capture_stdout=True, capture_stderr=True)
        return

    duration = probe_duration(input_file)
    report(fraction=0 if duration else None)
    args = stream.global_args('-progress', 'pipe:1', '-nostats').compile()
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    # Drain stderr in parallel: a full pipe would block ffmpeg
    stderr_chunks: list[bytes] = []
    reader = threading.Thread(target=lambda: stderr_chunks.append(process.stderr.read()), daemon=True)
    reader.start()
    for raw_line in process.stdout:
        fraction = parse_ffmpeg_progress(raw_line.decode('utf-8', errors='replace'), duration)
        if fraction is not None:
            report(fraction=fraction)
    process.wait()
    reader.join()
    if process.returncode != 0:
        raise ffmpeg.Error('ffmpeg', b'', b''.join(stderr_chunks))


def download_fraction(status: dict) -> float | None:
    """Progress of a yt-dlp download, from a ``progress_hooks`` status

    When video and audio are downloaded separately before being merged, the
    progress covers both files (weighted by their size when known).

    :param dict status: Status given by yt-dlp to the progress hooks
    :return: Fraction done, or None when the total size is unknown"""
    if status.get('status') == 'finished':
        current_fraction = 1.0
    else:
        total = status.get('total_bytes') or status.get('total_bytes_estimate')
        if not total:
            return None
        current_fraction = min(1.0, (status.get('downloaded_bytes') or 0) / total)

    info = status.get('info_dict') or {}
    parts = info.get('requested_formats') or []
    format_ids = [part.get('format_id') for part in parts]
    if len(parts) < 2 or info.get('format_id') not in format_ids:
        return current_fraction

    index = format_ids.index(info.get('format_id'))
    sizes = [part.get('filesize') or part.get('filesize_approx') for part in parts]
    if not all(sizes):
        sizes = [1] * len(parts)
    return (sum(sizes[:index]) + current_fraction * sizes[index]) / sum(sizes)


def entry_detail(info: dict) -> str:
    """``2/5`` when the media is part of a playlist/carousel, empty otherwise"""
    index, count = info.get('playlist_index'), info.get('n_entries')
    if index and count and count > 1:
        return f"{index}/{count}"
    return ''


def yt_dlp_progress_hook(status: dict) -> None:
    """yt-dlp progress hook updating the current job"""
    if status.get('status') not in ('downloading', 'finished'):
        return
    report('Downloading', download_fraction(status), entry_detail(status.get('info_dict') or {}))


def yt_dlp_postprocessor_hook(status: dict) -> None:
    """yt-dlp postprocessor hook: merging video and audio has no measurable progress"""
    if status.get('status') == 'started' and status.get('postprocessor') in ('Merger', 'FFmpegMerger'):
        report('Merging video and audio')
