"""Tests for youtube_downloader.YoutubeDownloader (yt-dlp mocked)."""
import os
from unittest.mock import MagicMock

import pytest
from yt_dlp.utils import DownloadError

import youtube_downloader as ytmod
from tests.helpers import has_log
from youtube_downloader import YoutubeDownloader


class FakeYDL:
    """Minimal stand-in for yt_dlp.YoutubeDL used as a context manager."""

    instances = []

    def __init__(self, opts, info=None, filenames=None):
        self.opts = opts
        self.info = info
        self.filenames = filenames or {}
        FakeYDL.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        self.extracted = (url, download)
        return self.info

    def prepare_filename(self, info):
        return self.filenames[info["id"]]


@pytest.fixture
def ydl_factory(monkeypatch):
    FakeYDL.instances = []

    def install(info, filenames):
        monkeypatch.setattr(ytmod, "YoutubeDL", lambda opts: FakeYDL(opts, info, filenames))
        return FakeYDL.instances

    return install


@pytest.fixture
def classic(mocker):
    m = mocker.patch.object(ytmod, "ClassicConverter")
    m.return_value.convert.return_value = True
    m.return_value.output_file = "/out/converted.mp3"
    return m


def test_defaults(tmp_path):
    y = YoutubeDownloader("u", str(tmp_path))
    assert (y.quality, y.media, y.format, y.resolution, y.codec, y.medias_list) == (
        "highest", "video", "mp4", "best", "best", []
    )


@pytest.mark.parametrize(
    "res,codec,expected",
    [
        ("best", "best", "bestvideo+bestaudio/best"),
        ("720", "best", "bestvideo[height<=720]+bestaudio/best[height<=720]/bestvideo+bestaudio/best"),
        ("best", "vp9", "bestvideo[vcodec^=vp9]+bestaudio/best[vcodec^=vp9]/bestvideo+bestaudio/best"),
        ("1080", "avc", "bestvideo[height<=1080][vcodec^=avc]+bestaudio/best[height<=1080][vcodec^=avc]/bestvideo+bestaudio/best"),
        ("2160", "av01", "bestvideo[height<=2160][vcodec^=av01]+bestaudio/best[height<=2160][vcodec^=av01]/bestvideo+bestaudio/best"),
    ],
)
def test_get_yt_dlp_format(tmp_path, res, codec, expected):
    assert YoutubeDownloader("u", str(tmp_path), resolution=res, codec=codec).get_yt_dlp_format() == expected


def test_soundcloud_format_excludes_previews(tmp_path):
    y = YoutubeDownloader("https://soundcloud.com/a/song", str(tmp_path), resolution="720")
    assert y.get_yt_dlp_format() == "bestaudio[format_id!*=preview]/best[format_id!*=preview]"


def test_get_yt_dlp_format_without_attributes(tmp_path):
    y = YoutubeDownloader("u", str(tmp_path))
    del y.resolution
    del y.codec
    assert y.get_yt_dlp_format() == "bestvideo+bestaudio/best"


@pytest.mark.parametrize(
    "url,method",
    [
        ("https://www.youtube.com/playlist?list=PL1", "download_playlist"),
        ("https://www.youtube.com/watch?v=1", "download_video"),
        ("https://youtu.be/1", "download_video"),
        ("https://soundcloud.com/artist/sets/my-ep", "download_playlist"),
        ("https://soundcloud.com/artist/track", "download_video"),
        ("https://soundcloud.com/artist/my-playlist-song", "download_video"),
    ],
)
def test_download_dispatch(tmp_path, mocker, url, method):
    y = YoutubeDownloader(url, str(tmp_path))
    pl = mocker.patch.object(y, "download_playlist")
    vid = mocker.patch.object(y, "download_video")
    y.download()
    (pl if method == "download_playlist" else vid).assert_called_once_with()
    (vid if method == "download_playlist" else pl).assert_not_called()


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.youtube.com/playlist?list=PL1", True),
        ("https://www.youtube.com/watch?v=1", False),
        ("https://soundcloud.com/artist/sets/my-ep", True),
        ("https://m.soundcloud.com/artist/sets/my-ep", True),
        ("soundcloud.com/artist/sets/my-ep", True),
        ("https://SoundCloud.com/artist/sets/my-ep/s-SecretToken", True),
        ("https://soundcloud.com/artist/track", False),
        ("https://soundcloud.com/artist/track?in=artist/sets/my-ep", False),
        ("https://soundcloud.com/artist/my-playlist-song", False),
        ("https://soundcloud.com/artist/track?in=artist/sets/playlist", False),
        ("http://[::1/playlist", True),  # unparsable URL: legacy substring check
    ],
)
def test_is_playlist(tmp_path, url, expected):
    assert YoutubeDownloader(url, str(tmp_path)).is_playlist() is expected


class TestGetDownloadedPath:
    def test_prefers_requested_downloads(self):
        ydl = MagicMock()
        info = {"requested_downloads": [{"filepath": "/a.f137.mp4"}, {"filepath": "/final.mkv"}]}
        assert YoutubeDownloader.get_downloaded_path(ydl, info) == "/final.mkv"
        ydl.prepare_filename.assert_not_called()

    @pytest.mark.parametrize("info", [{}, {"requested_downloads": []}, {"requested_downloads": [{}]}])
    def test_falls_back_to_prepare_filename(self, info):
        ydl = MagicMock()
        ydl.prepare_filename.return_value = "/guess.webm"
        assert YoutubeDownloader.get_downloaded_path(ydl, info) == "/guess.webm"


class TestDownloadVideo:
    def test_wrapped_single_entry_is_unwrapped(self, tmp_path, ydl_factory, classic, mocker):
        """Twitter/X returns a one-entry playlist for a single video post."""
        fm = mocker.patch.object(ytmod, "FileManager")
        target = str(tmp_path / "tweet.mp4")
        ydl_factory({"_type": "playlist", "title": "t", "entries": [{"id": "1"}]}, {"1": target})
        y = YoutubeDownloader("https://x.com/u/status/1", str(tmp_path), format="mp4")
        y.download_video()
        assert y.final_file_name == target
        assert y.medias_list == []
        fm.assert_not_called()

    def test_multi_video_post_is_zipped(self, tmp_path, ydl_factory, classic, mocker):
        fm = mocker.patch.object(ytmod, "FileManager")
        fm.return_value.zip_final_filename = "/out/post.zip"
        files = {"1": str(tmp_path / "a.mp4"), "2": str(tmp_path / "b.mp4")}
        ydl_factory({"_type": "playlist", "title": "A/B", "entries": [{"id": "1"}, None, {"id": "2"}]}, files)
        y = YoutubeDownloader("https://x.com/u/status/1", str(tmp_path), format="mp4")
        y.download_video()
        assert fm.call_args.args[0] == [files["1"], files["2"]]
        assert fm.call_args.args[2].startswith("A_B_")
        assert y.final_file_name == "/out/post.zip"

    @pytest.mark.parametrize("info", [None, {"_type": "playlist", "entries": []}])
    def test_nothing_downloaded_raises(self, tmp_path, ydl_factory, info):
        ydl_factory(info, {})
        with pytest.raises(ValueError):
            YoutubeDownloader("https://x.com/u/status/1", str(tmp_path)).download_video()

    def test_single_video_ignores_playlist_parameter(self, tmp_path, ydl_factory, classic):
        instances = ydl_factory({"id": "v"}, {"v": str(tmp_path / "t.mp4")})
        YoutubeDownloader("https://www.youtube.com/watch?v=v&list=PL1", str(tmp_path)).download_video()
        assert instances[0].opts["noplaylist"] is True
        assert instances[0].opts["js_runtimes"] == ytmod.get_js_runtimes()

    def test_progress_hooks_are_installed(self, tmp_path, ydl_factory, classic):
        instances = ydl_factory({"id": "v"}, {"v": str(tmp_path / "t.mp4")})
        YoutubeDownloader("https://youtu.be/v", str(tmp_path)).download_video()
        assert instances[0].opts["progress_hooks"] == [ytmod.yt_dlp_progress_hook]
        assert instances[0].opts["postprocessor_hooks"] == [ytmod.yt_dlp_postprocessor_hook]

    def test_same_format_no_conversion(self, tmp_path, ydl_factory, classic, logs):
        target = str(tmp_path / "Title_20260101-000000.mp4")
        instances = ydl_factory({"id": "v"}, {"v": target})
        y = YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mp4", resolution="720")
        y.download_video()
        opts = instances[0].opts
        assert opts["format"].startswith("bestvideo[height<=720]+bestaudio/")
        assert opts["format"].endswith("/bestvideo+bestaudio/best")
        assert opts["outtmpl"].startswith(os.path.join(str(tmp_path), "%(title).80s_"))
        assert opts["outtmpl"].endswith("%(playlist_index&_{}|)s.%(ext)s")
        assert instances[0].extracted == ("https://youtu.be/v", True)
        classic.assert_not_called()
        assert y.final_file_name == target
        assert has_log(logs(), "INFO", "Downloaded")

    def test_other_format_is_converted(self, tmp_path, ydl_factory, classic):
        target = tmp_path / "Title.webm"
        target.write_bytes(b"x")
        ydl_factory({"id": "v"}, {"v": str(target)})
        y = YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mp3")
        y.download_video()
        classic.assert_called_once_with(str(target), "mp3")
        assert not target.exists()
        assert y.final_file_name == "/out/converted.mp3"

    def test_tiktok_is_always_converted(self, tmp_path, ydl_factory, classic):
        ydl_factory({"id": "v"}, {"v": str(tmp_path / "t.mp4")})
        y = YoutubeDownloader("https://www.tiktok.com/@a/video/1", str(tmp_path), format="mp4")
        y.download_video()
        classic.assert_called_once()

    def test_conversion_failure_is_logged(self, tmp_path, ydl_factory, classic, logs):
        classic.return_value.convert.return_value = False
        ydl_factory({"id": "v"}, {"v": str(tmp_path / "t.webm")})
        with pytest.raises(RuntimeError, match="Could not convert t.webm to mp3"):
            YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mp3").download_video()
        assert has_log(logs(), "ERROR", "Error converting file")

    def test_soundcloud_audio_is_converted(self, tmp_path, ydl_factory, classic, mocker):
        """SoundCloud only has audio streams (e.g. HLS AAC in m4a)."""
        fm = mocker.patch.object(ytmod, "FileManager")
        target = tmp_path / "Track_20260101-000000.m4a"
        target.write_bytes(b"x")
        instances = ydl_factory({"id": "t", "ext": "m4a"}, {"t": str(target)})
        y = YoutubeDownloader("https://soundcloud.com/artist/track", str(tmp_path), format="mp3")
        y.download_video()
        assert instances[0].opts["format"] == "bestaudio[format_id!*=preview]/best[format_id!*=preview]"
        classic.assert_called_once_with(str(target), "mp3")
        assert not target.exists()
        assert y.final_file_name == "/out/converted.mp3"
        assert y.medias_list == []
        fm.assert_not_called()

    def test_title_containing_webm_is_preserved(self, tmp_path, ydl_factory, classic):
        target = str(tmp_path / "my webm tutorial.mkv")
        ydl_factory({"id": "v"}, {"v": target})
        y = YoutubeDownloader("https://youtu.be/v", str(tmp_path), format="mkv")
        y.download_video()
        assert y.final_file_name == target


class TestDownloadPlaylist:
    def test_playlist_is_zipped(self, tmp_path, ydl_factory, classic, mocker):
        fm = mocker.patch.object(ytmod, "FileManager")
        fm.return_value.zip_final_filename = "/out/My_List.zip"
        info = {"title": "My/List", "entries": [{"id": "1", "title": "one"}, {"id": "2", "title": "two"}]}
        files = {"1": str(tmp_path / "pl" / "one.mp4"), "2": str(tmp_path / "pl" / "two.mp4")}
        instances = ydl_factory(info, files)
        y = YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp4")
        y.download_playlist()
        assert "%(playlist).80s_" in instances[0].opts["outtmpl"]
        assert instances[0].opts["js_runtimes"] == ytmod.get_js_runtimes()
        assert y.medias_list == [files["1"], files["2"]]
        fm.assert_called_once_with(y.medias_list, str(tmp_path), "My_List")
        fm.return_value.make_archive.assert_called_once_with()
        assert y.final_file_name == "/out/My_List.zip"
        classic.assert_not_called()

    def test_playlist_entries_are_converted(self, tmp_path, ydl_factory, classic, mocker):
        mocker.patch.object(ytmod, "FileManager")
        info = {"title": "L", "entries": [{"id": "1", "title": "one"}]}
        ydl_factory(info, {"1": str(tmp_path / "one.webm")})
        y = YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp3")
        y.download_playlist()
        assert y.medias_list == ["/out/converted.mp3"]

    def test_empty_playlist_raises(self, tmp_path, ydl_factory, mocker):
        fm = mocker.patch.object(ytmod, "FileManager")
        ydl_factory({"title": "L", "entries": []}, {})
        with pytest.raises(ValueError, match="No media could be downloaded"):
            YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path)).download_playlist()
        fm.assert_not_called()

    def test_extraction_failure_raises(self, tmp_path, ydl_factory):
        ydl_factory(None, {})
        with pytest.raises(ValueError, match="Could not extract playlist"):
            YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path)).download_playlist()

    def test_unavailable_entries_are_skipped(self, tmp_path, ydl_factory, mocker):
        mocker.patch.object(ytmod, "FileManager")
        info = {"title": "L", "entries": [None, {"id": "1", "title": "one"}]}
        ydl_factory(info, {"1": str(tmp_path / "L" / "one.mp4")})
        y = YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp4")
        y.download_playlist()
        assert y.medias_list == [str(tmp_path / "L" / "one.mp4")]

    def test_playlist_download_dir_is_removed(self, tmp_path, ydl_factory, mocker):
        mocker.patch.object(ytmod, "FileManager")
        pl_dir = tmp_path / "Weird ／ Name_STAMP"
        pl_dir.mkdir()
        info = {"title": "Weird / Name", "entries": [{"id": "1", "title": "one"}]}
        ydl_factory(info, {"1": str(pl_dir / "one.mp4")})
        YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp4").download_playlist()
        assert not pl_dir.exists()

    def test_soundcloud_set_skips_drm_tracks(self, tmp_path, ydl_factory, classic, mocker):
        """DRM protected tracks of a set are None entries (ignoreerrors): the rest is zipped."""
        missing = mocker.patch.object(ytmod.soundcloud_fallback, "missing_tracks", return_value=[])
        fm = mocker.patch.object(ytmod, "FileManager")
        fm.return_value.zip_final_filename = "/out/My EP.zip"
        info = {"title": "My EP", "entries": [None, {"id": "1", "title": "one"}, None, {"id": "2", "title": "two"}]}
        files = {"1": str(tmp_path / "one.m4a"), "2": str(tmp_path / "two.m4a")}
        instances = ydl_factory(info, files)
        y = YoutubeDownloader("https://soundcloud.com/artist/sets/my-ep", str(tmp_path), format="mp3")
        y.download()
        assert instances[0].opts["ignoreerrors"] is True
        assert classic.call_count == 2
        assert y.medias_list == ["/out/converted.mp3", "/out/converted.mp3"]
        assert y.final_file_name == "/out/My EP.zip"
        assert y.warnings == [
            "2 of the 4 items of the playlist could not be downloaded "
            "(DRM protected, preview only, private or unavailable) and are missing from the archive."
        ]
        missing.assert_called_once_with("https://soundcloud.com/artist/sets/my-ep", {"1", "2"})

    def test_soundcloud_drm_tracks_are_downloaded_from_youtube(self, tmp_path, ydl_factory, classic, mocker):
        mocker.patch.object(ytmod, "FileManager")
        pl_dir = tmp_path / "My EP_x"
        pl_dir.mkdir()
        info = {"title": "My EP", "entries": [{"id": "1", "title": "one"}, None, None, None]}
        ydl_factory(info, {"1": str(pl_dir / "one.m4a")})
        mocker.patch.object(ytmod.soundcloud_fallback, "missing_tracks", return_value=["u2", "u3", "u4"])
        tracks = {"u2": {"title": "Two", "artist": "A"}, "u3": None, "u4": {"title": "Four", "artist": "B"}}
        mocker.patch.object(ytmod.soundcloud_fallback, "track_metadata", side_effect=tracks.get)
        from_yt = mocker.patch.object(
            YoutubeDownloader, "download_from_youtube",
            side_effect=lambda track, directory, name: (os.path.join(directory, name + ".webm"), "yt") if track["title"] == "Two" else None,
        )
        y = YoutubeDownloader("https://soundcloud.com/artist/sets/my-ep", str(tmp_path), format="mp3")
        y.download_playlist()
        assert from_yt.call_args_list[0].args == ({"title": "Two", "artist": "A"}, str(pl_dir), "A - Two")
        assert classic.call_args_list[1].args == (str(pl_dir / "A - Two.webm"), "mp3")
        assert len(y.medias_list) == 2
        assert y.warnings == [
            "1 track is DRM protected or only a 30 seconds preview on SoundCloud and downloaded from YouTube instead: A - Two. "
            "Please check that it is the right recording.",
            "2 of the 4 items of the playlist could not be downloaded "
            "(DRM protected, preview only, private or unavailable) and are missing from the archive.",
        ]

    def test_soundcloud_set_fully_protected(self, tmp_path, ydl_factory, classic, mocker):
        """No track downloaded from SoundCloud: the YouTube files get their own directory, removed after zipping."""
        mocker.patch.object(ytmod, "FileManager")
        ydl_factory({"title": "My EP", "entries": [None]}, {})
        mocker.patch.object(ytmod.soundcloud_fallback, "missing_tracks", return_value=["u1"])
        mocker.patch.object(ytmod.soundcloud_fallback, "track_metadata", return_value={"title": "One"})
        dirs = []

        def from_yt(track, directory, name):
            dirs.append(directory)
            assert os.path.isdir(directory)
            return os.path.join(directory, name + ".webm"), "yt"

        mocker.patch.object(YoutubeDownloader, "download_from_youtube", side_effect=from_yt)
        y = YoutubeDownloader("https://soundcloud.com/artist/sets/my-ep", str(tmp_path), format="mp3")
        y.download_playlist()
        assert y.medias_list == ["/out/converted.mp3"]
        assert os.path.dirname(dirs[0]) == str(tmp_path)
        assert not os.path.exists(dirs[0])
        assert len(y.warnings) == 1

    def test_youtube_playlist_has_no_fallback(self, tmp_path, ydl_factory, mocker):
        mocker.patch.object(ytmod, "FileManager")
        missing = mocker.patch.object(ytmod.soundcloud_fallback, "missing_tracks")
        ydl_factory({"title": "L", "entries": [None, {"id": "1", "title": "one"}]}, {"1": str(tmp_path / "one.mp4")})
        YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp4").download_playlist()
        missing.assert_not_called()

    def test_complete_playlist_has_no_warning(self, tmp_path, ydl_factory, mocker):
        mocker.patch.object(ytmod, "FileManager")
        ydl_factory({"title": "L", "entries": [{"id": "1", "title": "one"}]}, {"1": str(tmp_path / "one.mp4")})
        y = YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path), format="mp4")
        y.download_playlist()
        assert y.warnings == []

    def test_options(self, tmp_path, ydl_factory, mocker):
        mocker.patch.object(ytmod, "FileManager")
        instances = ydl_factory({"title": "L", "entries": [{"id": "1", "title": "one"}]}, {"1": str(tmp_path / "one.mp4")})
        YoutubeDownloader("https://youtube.com/playlist?list=1", str(tmp_path)).download_playlist()
        assert instances[0].opts["ignoreerrors"] is True


# --------------------------------------------------------------------------- #
# JavaScript runtime (deno) for YouTube challenges
# --------------------------------------------------------------------------- #
def test_js_runtimes_uses_bundled_deno(monkeypatch):
    import sys
    import types

    monkeypatch.setitem(sys.modules, "deno", types.SimpleNamespace(find_deno_bin=lambda: "/venv/bin/deno"))
    assert ytmod.get_js_runtimes() == {"deno": {"path": "/venv/bin/deno"}}


def test_js_runtimes_falls_back_to_path(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "deno", None)  # makes ``import deno`` fail
    assert ytmod.get_js_runtimes() == {"deno": {}}


# --------------------------------------------------------------------------- #
# SoundCloud tracks downloaded from YouTube
# --------------------------------------------------------------------------- #
class RaisingYDL(FakeYDL):
    def extract_info(self, url, download=True):
        raise DownloadError(self.info)


class TestYoutubeFallback:
    def test_download_from_youtube(self, tmp_path, ydl_factory, mocker):
        find = mocker.patch.object(ytmod.soundcloud_fallback, "find_on_youtube", return_value={"url": "yt-url", "title": "YT"})
        instances = ydl_factory({"id": "y"}, {"y": str(tmp_path / "A - B%.webm")})
        y = YoutubeDownloader("https://soundcloud.com/a/sets/s", str(tmp_path))
        assert y.download_from_youtube({"title": "B"}, str(tmp_path), "A - B%/C") == (str(tmp_path / "A - B%.webm"), "YT")
        find.assert_called_once_with({"title": "B"})
        opts = instances[0].opts
        assert opts["format"] == "bestaudio/best"
        assert opts["outtmpl"] == os.path.join(str(tmp_path), "A - B%%_C.%(ext)s")
        assert instances[0].extracted == ("yt-url", True)

    def test_not_found_on_youtube(self, tmp_path, ydl_factory, mocker):
        mocker.patch.object(ytmod.soundcloud_fallback, "find_on_youtube", return_value=None)
        instances = ydl_factory({"id": "y"}, {})
        assert YoutubeDownloader("u", str(tmp_path)).download_from_youtube({"title": "B"}, str(tmp_path), "B") is None
        assert instances == []

    def test_youtube_download_failure(self, tmp_path, monkeypatch, mocker):
        mocker.patch.object(ytmod.soundcloud_fallback, "find_on_youtube", return_value={"url": "yt-url"})
        monkeypatch.setattr(ytmod, "YoutubeDL", lambda opts: RaisingYDL(opts, "unavailable"))
        assert YoutubeDownloader("u", str(tmp_path)).download_from_youtube({"title": "B"}, str(tmp_path), "B") is None

    @pytest.mark.parametrize("error", [
        "ERROR: [soundcloud] 1: This video is DRM protected",
        "ERROR: [soundcloud] 1: Requested format is not available. Use --list-formats for a list of available formats",
    ])
    def test_single_drm_or_preview_track(self, tmp_path, monkeypatch, classic, mocker, error):
        monkeypatch.setattr(ytmod, "YoutubeDL", lambda opts: RaisingYDL(opts, error))
        mocker.patch.object(ytmod.soundcloud_fallback, "track_metadata", return_value={"title": "Song", "artist": "A"})
        from_yt = mocker.patch.object(YoutubeDownloader, "download_from_youtube", return_value=(str(tmp_path / "A - Song.webm"), "A - Song (Official)"))
        y = YoutubeDownloader("https://soundcloud.com/a/song", str(tmp_path), format="mp3")
        y.download()
        assert from_yt.call_args.args[2].startswith("A - Song_")
        assert y.final_file_name == "/out/converted.mp3"
        assert y.medias_list == []
        assert y.warnings == [
            "This track is DRM protected or only a 30 seconds preview on SoundCloud: "
            "it was downloaded from YouTube instead "
            "(A - Song (Official)). Please check that it is the right recording."
        ]

    @pytest.mark.parametrize("track, found", [(None, None), ({"title": "Song"}, None)])
    def test_single_drm_track_not_found(self, tmp_path, monkeypatch, mocker, track, found):
        monkeypatch.setattr(ytmod, "YoutubeDL", lambda opts: RaisingYDL(opts, "This video is DRM protected"))
        mocker.patch.object(ytmod.soundcloud_fallback, "track_metadata", return_value=track)
        mocker.patch.object(YoutubeDownloader, "download_from_youtube", return_value=found)
        with pytest.raises(ValueError, match="cannot be downloaded in full from SoundCloud and was not found on YouTube"):
            YoutubeDownloader("https://soundcloud.com/a/song", str(tmp_path), format="mp3").download()

    @pytest.mark.parametrize(
        "url, message",
        [
            ("https://soundcloud.com/a/song", "HTTP Error 404"),
            ("https://youtube.com/watch?v=1", "This video is DRM protected"),
        ],
    )
    def test_other_download_errors_are_raised(self, tmp_path, monkeypatch, mocker, url, message):
        monkeypatch.setattr(ytmod, "YoutubeDL", lambda opts: RaisingYDL(opts, message))
        fallback = mocker.patch.object(YoutubeDownloader, "download_drm_track")
        with pytest.raises(DownloadError):
            YoutubeDownloader(url, str(tmp_path)).download()
        fallback.assert_not_called()
