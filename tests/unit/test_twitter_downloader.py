"""Tests for twitter_downloader.TwitterDownloader (twitsave HTML mocked)."""
import os

import pytest

import twitter_downloader as tmod
from tests.helpers import has_log
from twitter_downloader import TwitterDownloader

TWEET = "https://x.com/user/status/123"
API = f"https://twitsave.com/info?url={TWEET}"

TWITSAVE_HTML = """
<html><body>
  <div class="leading-tight"><p class="m-2">Funny cat!! #cats @user</p></div>
  <div class="origin-top-right">
    <a href="https://cdn.example/high.mp4">1080p</a>
    <a href="https://cdn.example/low.mp4">360p</a>
  </div>
</body></html>
"""


@pytest.fixture
def td(tmp_path):
    return TwitterDownloader(TWEET, str(tmp_path), format="mp4")


def test_default_format(tmp_path):
    assert TwitterDownloader(TWEET, str(tmp_path)).format == "mp4"


def test_download_picks_highest_quality(td, requests_mock, mocker, tmp_path):
    requests_mock.get(API, text=TWITSAVE_HTML)
    dv = mocker.patch.object(td, "download_video")
    td.download()
    url, name = dv.call_args.args
    assert url == "https://cdn.example/high.mp4"
    assert name == os.path.join(str(tmp_path), "Funny cat cats user.mp4")


def test_download_falls_back_to_gif_when_no_button(td, requests_mock, mocker):
    requests_mock.get(API, text="<html><body>nothing</body></html>")
    gif = mocker.patch.object(td, "download_gif")
    td.download()
    gif.assert_called_once_with()


def test_download_gif_uses_youtube_downloader(td, mocker):
    yt = mocker.patch.object(tmod, "YoutubeDownloader")
    yt.return_value.final_file_name = "/out/g.mp4"
    yt.return_value.medias_list = ["x"]
    td.download_gif()
    yt.assert_called_once_with(TWEET, td.output_path, format="mp4")
    yt.return_value.download.assert_called_once_with()
    assert td.final_file_name == "/out/g.mp4"
    assert td.medias_list == ["x"]


def test_download_video_streams_to_file_and_converts(td, requests_mock, mocker, tmp_path, logs):
    body = b"V" * 3000
    requests_mock.get("https://cdn.example/v.mp4", content=body, headers={"content-length": "3000"})
    conv = mocker.patch.object(td, "convert_file")
    target = tmp_path / "clip.mp4"
    td.download_video("https://cdn.example/v.mp4", str(target))
    assert target.read_bytes() == body
    conv.assert_called_once_with("mp4")
    assert has_log(logs(), "INFO", "Downloaded")


def test_download_video_relative_name_goes_to_output(td, requests_mock, mocker, tmp_path):
    requests_mock.get("https://cdn.example/v.mp4", content=b"x")
    mocker.patch.object(td, "convert_file")
    td.download_video("https://cdn.example/v.mp4", "rel.mp4")
    assert (tmp_path / "rel.mp4").exists()


def test_check_url_website_without_argv_logs_error(td, monkeypatch, logs):
    monkeypatch.setattr(tmod.sys, "argv", ["prog"])
    td.check_url_website()
    assert has_log(logs(), "ERROR", "Please provide the Twitter video URL")


def test_check_url_website_with_url(td, monkeypatch, mocker):
    monkeypatch.setattr(tmod.sys, "argv", ["prog", TWEET])
    dl = mocker.patch.object(td, "download")
    td.check_url_website()
    dl.assert_called_once_with()


def test_download_video_reports_progress(td, requests_mock, mocker, tmp_path, job):
    requests_mock.get("https://cdn.example/v.mp4", content=b"V" * 3000, headers={"content-length": "3000"})
    mocker.patch.object(td, "convert_file")
    spy = mocker.spy(job, "update")
    td.download_video("https://cdn.example/v.mp4", str(tmp_path / "clip.mp4"))
    assert (job.stage, job.percent) == ("Downloading", 100.0)
    assert len(spy.call_args_list) >= 3


def test_download_video_without_size_is_indeterminate(td, requests_mock, mocker, tmp_path, job):
    requests_mock.get("https://cdn.example/v.mp4", content=b"V" * 10, headers={"content-length": "0"})
    mocker.patch.object(td, "convert_file")
    td.download_video("https://cdn.example/v.mp4", str(tmp_path / "clip.mp4"))
    assert (job.stage, job.percent) == ("Downloading", None)
