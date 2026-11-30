"""/download_page/<token>/ and /download/<token>/."""
from datetime import timedelta

import pytest

from tests.helpers import known_bug

EXPIRED_MSG = ("error", "The download link has expired or is invalid.")


class TestDownloadPage:
    def test_valid_token(self, client, make_media, make_token):
        media = make_media("song.mp3", "mp3", content=b"x" * (3 * 1024 * 1024 // 2))
        tok = make_token(media)
        r = client.get(f"/download_page/{tok.token}/")
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        assert "song.mp3" in html
        assert "1.5 MB" in html
        assert f"/download/{tok.token}/" in html
        assert "audio/mpeg" in html  # audio preview branch

    @pytest.mark.parametrize(
        "filetype,marker",
        [("png", "<img"), ("svg (autotrace)", "<img"), ("mp4", "video/mp4"), ("zip", "")],
    )
    def test_preview_by_category(self, client, make_media, make_token, filetype, marker):
        media = make_media(f"f.{filetype.split()[0]}", filetype)
        tok = make_token(media)
        html = client.get(f"/download_page/{tok.token}/").get_data(as_text=True)
        assert marker in html

    def test_unknown_token(self, client, flashes):
        r = client.get("/download_page/does-not-exist/")
        assert r.status_code == 302
        assert r.headers["Location"].endswith("/")
        assert EXPIRED_MSG in flashes()

    def test_expired_token(self, client, make_media, make_token, flashes):
        tok = make_token(make_media(), expires_delta=timedelta(seconds=-1))
        r = client.get(f"/download_page/{tok.token}/")
        assert r.status_code == 302
        assert EXPIRED_MSG in flashes()

    def test_token_without_media(self, client, db_session, flashes):
        from datetime import datetime

        from models import DownloadToken

        db_session.add(DownloadToken(token="orphan", filename="gone.mp3", expires_at=datetime.now() + timedelta(hours=1)))
        db_session.commit()
        r = client.get("/download_page/orphan/")
        assert r.status_code == 302
        assert EXPIRED_MSG in flashes()


class TestDownload:
    def test_valid_token_sends_attachment(self, client, make_media, make_token):
        tok = make_token(make_media("song.mp3", content=b"MP3DATA"))
        r = client.get(f"/download/{tok.token}/")
        assert r.status_code == 200
        assert r.data == b"MP3DATA"
        assert r.headers["Content-Disposition"].startswith("attachment")
        assert "song.mp3" in r.headers["Content-Disposition"]
        r.close()

    def test_expired(self, client, make_media, make_token, flashes):
        tok = make_token(make_media(), expires_delta=timedelta(minutes=-5))
        r = client.get(f"/download/{tok.token}/")
        assert r.status_code == 302
        assert EXPIRED_MSG in flashes()

    def test_unknown(self, client, flashes):
        r = client.get("/download/nope/")
        assert r.status_code == 302
        assert EXPIRED_MSG in flashes()

    @known_bug("send_file on a file deleted from disk raises FileNotFoundError -> HTTP 500 (app.py:214)")
    def test_file_deleted_from_disk_is_handled(self, client, make_media, make_token, isolated_fs):
        media = make_media("gone.mp3")
        tok = make_token(media)
        (isolated_fs.output / "gone.mp3").unlink()
        assert client.get(f"/download/{tok.token}/").status_code in (302, 404)

    def test_token_reusable_until_expiry(self, client, make_media, make_token):
        tok = make_token(make_media("song.mp3", content=b"A"))
        for _ in range(3):
            r = client.get(f"/download/{tok.token}/")
            assert r.status_code == 200
            r.close()
