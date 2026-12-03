"""Live download tests: every supported site, every media family, single & multi media.

Opt-in only (excluded from PR CI):
    pytest tests/live -m network                  # Internet only
    pytest tests/live -m "network or docker"      # + Spotify (spotdl docker image + secrets)

Examples are deliberately tiny (few seconds / KB) so the whole run stays short.
Public posts can disappear: when a test fails, first check the URL in a browser.
SoundCloud goes through yt-dlp like YouTube / TikTok.
Reddit posts need account cookies or OAuth credentials (src/secrets) from server IPs.
"""
import io
import os
import re

import pytest

from tests.helpers import requires_ffmpeg
from tests.live.conftest import assert_audio_only, assert_image, assert_video, streams, zip_names
from utils import REDDIT_CLIENT_ID, REDDIT_COOKIES_FILE

pytestmark = [pytest.mark.network, requires_ffmpeg]

YT_VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"        # "Me at the zoo", 19 s
YT_SHORT_LINK = "https://youtu.be/jNQXAC9IVRw"
YT_PLAYLIST = "https://www.youtube.com/playlist?list=PLt5yu3-wZAlQAaPZ5Z-rJoTdbT-45Q7c0"  # 1 x 6 s
TIKTOK_VIDEO = "https://www.tiktok.com/@scout2015/video/6718335390845095173"
TWEET_SINGLE = "https://x.com/captainamerica/status/719944021058060289"         # 1 video, 3 s
TWEET_MULTI = "https://twitter.com/primevideouk/status/1578401165338976258"     # 2 videos
INSTA_REEL_AUDIO = "https://www.instagram.com/reel/CDUMkliABpa/"
INSTA_REEL_SILENT = "https://www.instagram.com/reel/Chunk8-jurw/"
INSTA_PHOTO = "https://www.instagram.com/p/BsOGulcndj-/"                    # world record egg
SPOTIFY_TRACK = "https://open.spotify.com/track/22ea9e9wspXjaR7qfqfsdS"      # Blitzkrieg Bop, 2:13
SPOTIFY_ALBUM = "https://open.spotify.com/album/6Fqbn50OIzVdlKYqWjyHdD"      # 2 tracks
SPOTIFY_PLAYLIST = "https://open.spotify.com/playlist/0xNBp8mYSuS7BAHNM3PK8L"
SOUNDCLOUD_TRACK = "https://soundcloud.com/ethmusic/lostin-powers-she-so-heavy"  # 2:23, m4a only
SOUNDCLOUD_SET = "https://soundcloud.com/the-concept-band/sets/the-royal-concept-ep"  # 6 tracks, 3 DRM
REDDIT_VIDEO_POST = "https://www.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/"
REDDIT_VIDEO = "https://v.redd.it/zv89llsvexdz"                              # video of that post, 15 s


# --------------------------------------------------------------------------- #
# YouTube
# --------------------------------------------------------------------------- #
class TestYoutube:
    @pytest.mark.parametrize("fmt", ["mp4", "mkv", "webm", "avi"])
    def test_video_containers(self, fetch, fmt):
        path = fetch(YT_VIDEO, fmt)
        assert path.endswith(f".{fmt}")
        s = assert_video(path)
        assert "audio" in s

    @pytest.mark.parametrize("fmt,codec", [("mp3", "mp3"), ("wav", "pcm_s16le"), ("flac", "flac"), ("ogg", "vorbis")])
    def test_audio(self, fetch, fmt, codec):
        assert_audio_only(fetch(YT_SHORT_LINK, fmt), codec)

    @pytest.mark.parametrize("fmt,pil", [("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")])
    def test_still_image(self, fetch, fmt, pil):
        assert assert_image(fetch(YT_VIDEO, fmt), pil) == (320, 240)

    def test_animated_gif(self, fetch):
        from PIL import Image

        with Image.open(fetch(YT_VIDEO, "gif")) as im:
            assert im.format == "GIF" and im.n_frames > 1

    def test_resolution_and_codec(self, fetch):
        assert_video(fetch(YT_VIDEO, "mp4", resolution="144", codec="avc"), max_height=144, vcodec="h264")

    def test_vp9_codec_kept_in_webm(self, fetch):
        assert_video(fetch(YT_VIDEO, "webm", resolution="240", codec="vp9"), max_height=240, vcodec="vp9")

    def test_unavailable_codec_falls_back(self, fetch):
        """av01 does not exist for this 2005 video: best available stream is used."""
        assert_video(fetch(YT_VIDEO, "mp4", resolution="144", codec="av01"))

    def test_video_url_with_list_downloads_only_the_video(self, fetch):
        path = fetch(f"{YT_VIDEO}&list=PLt5yu3-wZAlQAaPZ5Z-rJoTdbT-45Q7c0", "mp3")
        assert path.endswith(".mp3")

    @pytest.mark.parametrize("fmt", ["mp4", "mp3"])
    def test_playlist_is_zipped(self, fetch, isolated_fs, fmt):
        path = fetch(YT_PLAYLIST, fmt)
        assert path.endswith(".zip")
        names = zip_names(path)
        assert names and all(n.endswith(f".{fmt}") for n in names)
        assert [p.name for p in isolated_fs.output.iterdir()] == [os.path.basename(path)], "no leftovers"


# --------------------------------------------------------------------------- #
# TikTok (through yt-dlp)
# --------------------------------------------------------------------------- #
class TestTiktok:
    def test_video(self, fetch):
        assert_video(fetch(TIKTOK_VIDEO, "mp4"))

    def test_audio(self, fetch):
        assert_audio_only(fetch(TIKTOK_VIDEO, "mp3"), "mp3")

    def test_image(self, fetch):
        assert_image(fetch(TIKTOK_VIDEO, "jpg"), "JPEG")


# --------------------------------------------------------------------------- #
# Twitter / X (twitsave, yt-dlp fallback)
# --------------------------------------------------------------------------- #
class TestTwitter:
    def test_single_video(self, fetch):
        assert_video(fetch(TWEET_SINGLE, "mp4"))

    def test_single_video_to_audio(self, fetch):
        assert_audio_only(fetch(TWEET_SINGLE, "mp3"), "mp3")

    def test_single_video_to_image(self, fetch):
        assert_image(fetch(TWEET_SINGLE, "png"), "PNG")

    def test_multi_video_post_is_zipped(self, fetch):
        path = fetch(TWEET_MULTI, "mp4")
        if path.endswith(".zip"):
            names = zip_names(path)
            assert len(names) == 2 and len(set(names)) == 2
        else:  # twitsave answered with the first video only
            assert_video(path)


# --------------------------------------------------------------------------- #
# Instagram (instaloader session, yt-dlp fallback)
# --------------------------------------------------------------------------- #
class TestInstagram:
    def test_reel_video(self, fetch):
        assert_video(fetch(INSTA_REEL_SILENT, "mp4"))

    def test_reel_audio(self, fetch):
        assert_audio_only(fetch(INSTA_REEL_AUDIO, "mp3"), "mp3")

    def test_reel_image(self, fetch):
        assert_image(fetch(INSTA_REEL_AUDIO, "jpg"), "JPEG")

    @pytest.mark.parametrize("fmt,pil_format", [("jpg", "JPEG"), ("png", "PNG")])
    def test_photo_post(self, fetch, fmt, pil_format):
        assert_image(fetch(INSTA_PHOTO, fmt), pil_format)

    def test_reel_without_audio_to_mp3_fails_cleanly(self, isolated_fs):
        import web

        assert web.WebDownloader(INSTA_REEL_SILENT, "mp3").setup_download() is None


# --------------------------------------------------------------------------- #
# SoundCloud (through yt-dlp, audio only)
# --------------------------------------------------------------------------- #
class TestSoundcloud:
    @pytest.mark.parametrize("fmt,codec", [("mp3", "mp3"), ("flac", "flac")])
    def test_track(self, fetch, fmt, codec):
        assert_audio_only(fetch(SOUNDCLOUD_TRACK, fmt), codec)

    def test_track_opened_from_a_set(self, fetch):
        """``?in=<user>/sets/<name>`` must download the track only, not the set."""
        path = fetch(f"{SOUNDCLOUD_TRACK}?in=the-concept-band/sets/the-royal-concept-ep", "mp3")
        assert path.endswith(".mp3")

    def test_set_is_zipped_without_drm_tracks(self, fetch, isolated_fs):
        """DRM protected tracks are skipped, the others are zipped."""
        path = fetch(SOUNDCLOUD_SET, "mp3")
        assert path.endswith(".zip")
        names = zip_names(path)
        assert names and all(n.endswith(".mp3") for n in names)
        assert [p.name for p in isolated_fs.output.iterdir()] == [os.path.basename(path)], "no leftovers"


# --------------------------------------------------------------------------- #
# Reddit (v.redd.it through yt-dlp; posts need cookies or credentials on
# server IPs, which Reddit blocks for anonymous API requests)
# --------------------------------------------------------------------------- #
class TestReddit:
    def test_hosted_video_has_audio(self, fetch):
        s = assert_video(fetch(REDDIT_VIDEO, "mp4"))
        assert "audio" in s

    def test_hosted_video_to_audio(self, fetch):
        assert_audio_only(fetch(REDDIT_VIDEO, "mp3"), "mp3")

    @pytest.mark.skipif(not (REDDIT_CLIENT_ID or os.path.isfile(REDDIT_COOKIES_FILE)),
                        reason="no Reddit credentials nor cookies in src/secrets")
    def test_video_post_with_account(self, fetch):
        path = fetch(REDDIT_VIDEO_POST, "mp4")
        assert os.path.basename(path).startswith("That small heart attack")
        assert "audio" in assert_video(path)


# --------------------------------------------------------------------------- #
# Spotify (spotdl docker image + secrets)
# --------------------------------------------------------------------------- #
@pytest.mark.docker
@pytest.mark.timeout(400)
@pytest.mark.usefixtures("spotdl_ready")
class TestSpotify:
    def test_track_mp3(self, fetch, isolated_fs):
        path = fetch(SPOTIFY_TRACK, "mp3")
        assert_audio_only(path, "mp3")
        assert [p.name for p in isolated_fs.output.iterdir()] == [os.path.basename(path)], "temp dir removed"

    def test_track_converted(self, fetch):
        assert_audio_only(fetch(SPOTIFY_TRACK, "flac"), "flac")

    def test_album_is_zipped(self, fetch):
        path = fetch(SPOTIFY_ALBUM, "mp3")
        assert os.path.basename(path) == "Hey Ho Let's Go.zip"
        assert len(zip_names(path)) == 2

    def test_playlist_is_zipped(self, fetch):
        path = fetch(SPOTIFY_PLAYLIST, "mp3")
        assert path.endswith(".zip")
        assert zip_names(path)


# --------------------------------------------------------------------------- #
# Full HTTP flow
# --------------------------------------------------------------------------- #
def test_web_route_full_flow(client, isolated_fs):
    r = client.post("/web/", data={"url": YT_SHORT_LINK, "file-format": "mp3"})
    assert r.status_code == 302, r.data
    token = re.search(r"/download_page/([0-9a-f-]{36})/$", r.headers["Location"]).group(1)
    page = client.get(f"/download_page/{token}/").get_data(as_text=True)
    assert "audio/mpeg" in page
    dl = client.get(f"/download/{token}/")
    assert dl.status_code == 200
    out = isolated_fs.root / "dl.mp3"
    out.write_bytes(dl.data)
    dl.close()
    assert streams(str(out))["audio"]["codec_name"] == "mp3"


def test_unsupported_site_is_rejected(client):
    r = client.post("/web/", data={"url": "https://vimeo.com/76979871", "file-format": "mp4"})
    assert r.status_code == 302
    with client.session_transaction() as s:
        assert ("error", "An error occurred during the download. Please try again.") in s["_flashes"]


@pytest.mark.docker
@pytest.mark.usefixtures("autotrace_ready")
def test_autotrace_real(upload):
    from converter import ImageToVectorConverter

    c = ImageToVectorConverter(upload("png"), "svg")
    assert c.convert() is True
    with io.open(c.output_file) as f:
        assert "<svg" in f.read()
