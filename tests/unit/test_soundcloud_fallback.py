"""Tests for soundcloud_fallback (yt-dlp mocked)."""
import pytest
from yt_dlp.utils import DownloadError

import soundcloud_fallback as scf


class FakeYDL:
    """yt_dlp.YoutubeDL stand-in answering extract_info from a dict of URL -> info (or exception)."""

    def __init__(self, opts, answers):
        self.opts = opts
        self.answers = answers

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        assert download is False
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def ydl(monkeypatch):
    calls = []

    def install(answers):
        def factory(opts):
            calls.append(opts)
            return FakeYDL(opts, answers)

        monkeypatch.setattr(scf, "YoutubeDL", factory)
        return calls

    return install


TRACK = {"title": "Heart To Heart", "artist": "Mac DeMarco", "uploader": "mac-demarco", "duration": 211.2}


def test_is_unavailable_error():
    assert scf.is_unavailable_error(DownloadError("ERROR: [soundcloud] 614916867: This video is DRM protected"))
    assert scf.is_unavailable_error(DownloadError("ERROR: [soundcloud] 1: Requested format is not available. Use --list-formats"))
    assert not scf.is_unavailable_error(DownloadError("ERROR: [soundcloud] 1: HTTP Error 404"))


@pytest.mark.parametrize(
    "formats, expected",
    [
        ([{"format_id": "http_mp3_1_0_preview"}, {"format_id": "hls_opus_0_0_preview"}], True),
        ([{"format_id": "http_mp3_1_0_preview"}, {"format_id": "hls_aac_160k"}], False),
        ([{"format_id": "hls_aac_160k"}], False),
        ([], False),  # DRM protected: no format at all
        (None, False),
    ],
)
def test_is_preview_only(formats, expected):
    assert scf.is_preview_only({"formats": formats}) is expected


# --------------------------------------------------------------------------- #
# Names
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "track, expected",
    [
        (TRACK, "Mac DeMarco - Heart To Heart"),
        ({"title": "Mac DeMarco - Heart To Heart", "artist": "Mac DeMarco"}, "Mac DeMarco - Heart To Heart"),
        ({"title": "Song", "uploader": "Uploader"}, "Uploader - Song"),
        ({"title": "Song"}, "Song"),
        ({"title": "Song (Remastered)", "track": "Song", "artist": "A"}, "A - Song"),
    ],
)
def test_track_name(track, expected):
    assert scf.track_name(track) == expected


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Heart To Heart", "heart to heart"),
        ("Song (feat. Someone)", "song"),
        ("Song [Prod. Someone]", "song"),
        ("Song feat. Someone", "song"),
        ("Café Crème!", "café crème"),
    ],
)
def test_core_title(title, expected):
    assert scf.core_title(title) == expected


# --------------------------------------------------------------------------- #
# Matching
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "result",
    [
        {"title": "Heart To Heart", "duration": 212},
        {"title": "Mac DeMarco - Heart To Heart (Official Video)", "duration": 215},
        {"title": "MAC DEMARCO - HEART TO HEART (Lyrics)", "duration": 205},
    ],
)
def test_is_match(result):
    assert scf.is_match(TRACK, result)


@pytest.mark.parametrize(
    "result",
    [
        {"title": "Heart To Heart", "duration": None},
        {"title": "Heart To Heart", "duration": 230},  # other recording
        {"title": "Heart To Heart || 1 Hour loop", "duration": 3600},
        {"title": "Mac DeMarco - Heart To Heart (slowed + reverb)", "duration": 215},
        {"title": "Heart To Heart - Mac DeMarco (Live @ Festival)", "duration": 212},
        {"title": "Heart To Heart (Remix)", "duration": 211},
        {"title": "Another Song", "duration": 211},
    ],
)
def test_is_not_match(result):
    assert not scf.is_match(TRACK, result)


def test_track_without_duration_never_matches():
    assert not scf.is_match({"title": "Heart To Heart"}, {"title": "Heart To Heart", "duration": 211})


def test_unwanted_word_of_the_original_title_is_allowed():
    track = {"title": "Song (Live)", "duration": 200}
    assert scf.is_match(track, {"title": "Song (Live)", "duration": 200})


def test_long_track_has_proportional_tolerance():
    track = {"title": "Suite", "duration": 1200}
    assert scf.is_match(track, {"title": "Suite", "duration": 1230})
    assert not scf.is_match(track, {"title": "Suite", "duration": 1250})


def test_word_boundaries_for_unwanted_versions():
    track = {"title": "Alive", "duration": 200}
    assert scf.is_match(track, {"title": "Alive", "duration": 200})


# --------------------------------------------------------------------------- #
# yt-dlp calls
# --------------------------------------------------------------------------- #
def test_missing_tracks(ydl):
    set_url = "https://soundcloud.com/a/sets/s"
    calls = ydl({set_url: {"entries": [
        {"id": "1", "url": "https://soundcloud.com/a/one"},
        {"id": "2", "url": "https://soundcloud.com/a/two"},
        None,
        {"id": "3", "url": "https://soundcloud.com/a/three"},
    ]}})
    assert scf.missing_tracks(set_url, {"1"}) == ["https://soundcloud.com/a/two", "https://soundcloud.com/a/three"]
    assert calls[0]["extract_flat"] == "in_playlist"


def test_missing_tracks_listing_failure(ydl):
    ydl({"u": DownloadError("boom")})
    assert scf.missing_tracks("u", set()) == []


def test_track_metadata_ignores_missing_formats(ydl):
    calls = ydl({"u": TRACK})
    assert scf.track_metadata("u") == TRACK
    assert calls[0]["ignore_no_formats_error"] is True


@pytest.mark.parametrize("answer", [DownloadError("private"), None, {"id": "1"}])
def test_track_metadata_unreadable(ydl, answer):
    ydl({"u": answer})
    assert scf.track_metadata("u") is None


def test_find_on_youtube_picks_first_match(ydl):
    query = f"ytsearch{scf.SEARCH_RESULTS}:Mac DeMarco - Heart To Heart"
    ydl({query: {"entries": [
        {"title": "Heart To Heart (slowed + reverb)", "duration": 230, "url": "slowed"},
        None,
        {"title": "Heart To Heart", "duration": 212, "url": "official"},
        {"title": "Heart To Heart (Lyrics)", "duration": 211, "url": "lyrics"},
    ]}})
    assert scf.find_on_youtube(TRACK)["url"] == "official"


@pytest.mark.parametrize("answer", [DownloadError("boom"), None, {"entries": [{"title": "Other", "duration": 211, "url": "x"}]}])
def test_find_on_youtube_without_match(ydl, answer):
    ydl({f"ytsearch{scf.SEARCH_RESULTS}:Mac DeMarco - Heart To Heart": answer})
    assert scf.find_on_youtube(TRACK) is None


# --------------------------------------------------------------------------- #
# Preview only tracks (SoundCloud Go+): the duration is the preview's
# --------------------------------------------------------------------------- #
PREVIEW = {
    "title": "Looking Out for You", "artist": "Joy Again", "duration": 30.0,
    "formats": [{"format_id": "http_mp3_1_0_preview"}],
}


@pytest.mark.parametrize(
    "result",
    [
        {"title": "Joy Again - Looking Out for You", "duration": 199},
        {"title": "Looking Out for You", "channel": "Joy Again", "duration": 199},
        {"title": "Looking Out for You", "uploader": "Joy Again - Topic", "duration": 199},
    ],
)
def test_preview_matches_artist_instead_of_duration(result):
    assert scf.is_match(PREVIEW, result)


@pytest.mark.parametrize(
    "result",
    [
        {"title": "Looking Out for You", "channel": "Someone Else", "duration": 199},  # other artist
        {"title": "Joy Again - Looking Out for You", "duration": 30},  # another preview
        {"title": "Joy Again - Looking Out for You (1 hour)", "duration": 3600},
        {"title": "Joy Again - Looking Out for You", "duration": 1500},  # too long for a song
        {"title": "Joy Again - Looking Out for You (slowed)", "duration": 230},
        {"title": "Joy Again - Another Song", "duration": 199},
    ],
)
def test_preview_is_not_match(result):
    assert not scf.is_match(PREVIEW, result)


def test_preview_without_artist_never_matches():
    track = {**PREVIEW, "artist": None}
    assert not scf.is_match(track, {"title": "Looking Out for You", "duration": 199})


@pytest.mark.parametrize(
    "wanted, result, expected",
    [
        ("flaming hot cheetos", "clairo flamin hot cheetos", True),
        ("heart to heart", "mac demarco heart to heart lyrics", True),
        ("heart to heart", "mac demarco heart of gold", False),
        ("song", "long", False),
        ("", "anything", False),
    ],
)
def test_title_matches(wanted, result, expected):
    assert scf.title_matches(wanted, result) is expected


def test_preview_takes_the_most_common_duration(ydl):
    ydl({f"ytsearch{scf.SEARCH_RESULTS}:Joy Again - Looking Out for You": {"entries": [
        {"title": "Joy Again - Looking Out for You (Lyrics)", "duration": 95, "url": "cut"},
        {"title": "Joy Again - Looking Out for You", "duration": 124, "url": "official"},
        {"title": "Joy Again - Looking Out for You", "duration": 125, "url": "upload"},
        {"title": "Joy Again - Looking Out for You (Sessions)", "duration": 165, "url": "session"},
    ]}})
    assert scf.find_on_youtube(PREVIEW)["url"] == "official"


def test_preview_with_distinct_durations_keeps_the_rank(ydl):
    ydl({f"ytsearch{scf.SEARCH_RESULTS}:Joy Again - Looking Out for You": {"entries": [
        {"title": "Joy Again - Looking Out for You", "duration": 124, "url": "first"},
        {"title": "Joy Again - Looking Out for You", "duration": 180, "url": "second"},
    ]}})
    assert scf.find_on_youtube(PREVIEW)["url"] == "first"
