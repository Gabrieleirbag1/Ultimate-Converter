import os
import re
from http.cookiejar import LoadError, MozillaCookieJar
import threading
import time
import requests
from urllib.parse import urlparse, parse_qs, unquote
from tqdm import tqdm
from logs import log
from base_downloader import BaseDownloader
from file_manager import FileManager
from progress import report
from utils import REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_COOKIES_FILE

# Reddit asks API clients for a unique, descriptive User-Agent
# (https://github.com/reddit-archive/reddit/wiki/API#rules).
REDDIT_HEADERS = {
    "User-Agent": "python:ultimate-converter:v1.1 (Ultimate Converter)"
}

PUBLIC_API = "https://www.reddit.com/comments/{}.json?limit=1&raw_json=1"
OAUTH_API = "https://oauth.reddit.com/comments/{}?limit=1&raw_json=1"
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"

MISSING_CREDENTIALS_HELP = (
    "Reddit blocks anonymous requests from this server: export the cookies of a "
    "logged-in Reddit account to src/secrets/reddit-cookies.txt, or fill CLIENT_ID "
    "and CLIENT_SECRET of a Reddit 'script' app in src/secrets/reddit.secret"
)
COOKIES_BLOCKED_HELP = (
    "Reddit blocked the request even with the account cookies of "
    "src/secrets/reddit-cookies.txt: export them again from a logged-in browser"
)

# Hosts serving the media files themselves (CDN), never blocked like the API
MEDIA_HOSTS = ("i.redd.it", "preview.redd.it", "external-preview.redd.it")
FILE_EXTENSIONS = ("jpg", "jpeg", "png", "gif", "webp", "mp4")

# Kinds of media returned by resolve_medias
FILE = "file"      # direct file, downloaded with requests
STREAM = "stream"  # v.redd.it playlist or external site, downloaded with yt-dlp


_token_lock = threading.Lock()
_token: dict = {"value": None, "expires": 0.0}


def get_oauth_token(force_refresh: bool = False) -> str | None:
    """Application-only OAuth token, or None when no credentials are configured.

    The token is cached (Reddit gives it a 24 h lifetime) and shared by every
    download of the process.

    :param bool force_refresh: Ignore the cached token (e.g. it was revoked)"""
    if not (REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET):
        return None
    with _token_lock:
        if not force_refresh and _token["value"] and time.time() < _token["expires"]:
            return _token["value"]
        try:
            r = requests.post(
                TOKEN_URL, auth=(REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET),
                data={"grant_type": "client_credentials"},
                headers=REDDIT_HEADERS, timeout=10,
            )
            r.raise_for_status()
            payload = r.json()
            token = payload["access_token"]
        except (requests.RequestException, ValueError, KeyError) as e:
            raise ValueError(f"Could not get a Reddit OAuth token (check src/secrets/reddit.secret): {e}")
        _token["value"] = token
        _token["expires"] = time.time() + int(payload.get("expires_in", 3600)) - 60
        return token


def load_cookies() -> MozillaCookieJar | None:
    """Cookies of a logged-in Reddit account, or None when not configured.

    The file is read on every download so that refreshed cookies are used
    without restarting the app."""
    if not REDDIT_COOKIES_FILE or not os.path.isfile(REDDIT_COOKIES_FILE):
        return None
    jar = MozillaCookieJar(REDDIT_COOKIES_FILE)
    try:
        jar.load(ignore_discard=True, ignore_expires=True)
    except (LoadError, OSError) as e:
        log(f"Could not read Reddit cookies {REDDIT_COOKIES_FILE}: {e}", "WARNING")
        return None
    if not any(cookie.name == "reddit_session" for cookie in jar):
        log(f"No reddit_session cookie in {REDDIT_COOKIES_FILE}: is the account logged in?", "WARNING")
    return jar


class RedditDownloader(BaseDownloader):
    """Class to download reddit media

    :param str url: URL of the reddit media
    :param str output_path: Path to save the downloaded media
    :param str format: Format to convert the media to
    :param str final_file_name: Final name of the downloaded file
    :param list[str] medias_list: Media files downloaded from a gallery
    """
    def __init__(self, url: str, output_path: str, format: str = "mp4") -> None:
        super().__init__(url, output_path, format)
        self.final_file_name: str
        self.medias_list: list[str] = []
        self.title: str = ""

    def download(self):
        """Download every media of a reddit link (zipped when there are several)."""
        report('Fetching media information')
        medias = self.resolve_medias(self.url)
        if not medias:
            raise ValueError(f"No downloadable media found in {self.url}")

        for index, (media_url, kind) in enumerate(medias, start=1):
            report('Downloading', detail=f"{index}/{len(medias)}" if len(medias) > 1 else '')
            name = self.title or os.path.basename(urlparse(media_url).path)
            if len(medias) > 1:
                name = f"{name[:45]}_{index}"
            if kind == STREAM:
                self.download_stream(media_url, name)
            else:
                extension = self.get_extension(media_url)
                self.generate_file_name(name, extension)
                self.download_file(media_url, self.final_file_name)
                self.convert_file(extension)
            self.medias_list.append(self.final_file_name)

        if len(self.medias_list) > 1:
            file_manager = FileManager(self.medias_list, self.output_path, self.title or "reddit")
            file_manager.make_archive()
            self.final_file_name = file_manager.zip_final_filename
        else:
            self.medias_list = []

    def download_stream(self, url: str, name: str):
        """Download a video with yt-dlp: v.redd.it playlist (video + audio) or external link."""
        # Imported here to avoid a circular import and loading yt-dlp for pictures
        from youtube_downloader import YoutubeDownloader
        web_dl = YoutubeDownloader(url, self.output_path, format=self.format)
        web_dl.download_video()
        self.final_file_name = web_dl.final_file_name  # a zip for multi-video external posts
        if urlparse(url).hostname == "v.redd.it" and os.path.exists(self.final_file_name):
            # yt-dlp names playlists "HLSPlaylist": use the post title instead
            extension = self.final_file_name.rsplit('.', 1)[1]
            downloaded = self.final_file_name
            self.generate_file_name(name, extension)
            os.replace(downloaded, self.final_file_name)

    def resolve_medias(self, url: str) -> list[tuple[str, str]]:
        """
        Turn a Reddit URL into the list of its media, as (url, kind) tuples.

        Supported input types:
        1. reddit.com/r/<sub>/s/<id>          → short share link, follow the redirect
        2. reddit.com/.../comments/<id>/...  → post or comment, read via the API
           reddit.com/gallery/<id>, redd.it/<id>
        3. reddit.com/media?url=<encoded>     → unwrap the inner URL
        4. v.redd.it/<id>                     → HLS playlist, downloaded with yt-dlp
        5. preview.redd.it/...                → ensure format=mp4 for GIFs
        6. i.redd.it/...                      → direct static image
        """
        parsed = urlparse(url if "://" in url else "https://" + url)
        netloc = (parsed.hostname or "").lower()
        path = parsed.path

        # ── 1. Short share link  reddit.com/r/<sub>/s/<id> ───────────────────
        if "reddit.com" in netloc and re.match(r"^/(?:r|u|user)/[^/]+/s/\w+", path):
            resolved = self._resolve_reddit_share(url)
            if resolved == url:
                raise ValueError(f"Could not resolve Reddit share URL {url}")
            return self.resolve_medias(resolved)

        # ── 2. Post, comment or gallery page ─────────────────────────────────
        post_id = self.get_post_id(netloc, path)
        if post_id:
            return self._extract_media_from_post(post_id)

        # ── 3. reddit.com/media?url=<encoded preview URL> ────────────────────
        if path == "/media" and "reddit.com" in netloc:
            inner = parse_qs(parsed.query).get("url", [None])[0]
            if inner:
                return self.resolve_medias(unquote(inner))

        # ── 4. Hosted Reddit video ───────────────────────────────────────────
        if netloc == "v.redd.it":
            self.title = self.title or path.strip("/").split("/")[0]
            return [(self._video_playlist(url), STREAM)]

        # ── 5. preview.redd.it — ensure GIFs are served as mp4 ───────────────
        if netloc.endswith("preview.redd.it"):
            return [(self._ensure_mp4(url), FILE)]

        # ── 6. i.redd.it — direct static image, nothing to do ────────────────
        if netloc == "i.redd.it":
            return [(url, FILE)]

        raise ValueError(f"Unsupported Reddit URL: {url}")

    @staticmethod
    def get_post_id(netloc: str, path: str) -> str | None:
        """Id of the post a Reddit page URL points to, if any."""
        if netloc in ("redd.it", "www.redd.it"):
            match = re.match(r"^/(\w+)/?$", path)
            return match.group(1) if match else None
        if "reddit.com" not in netloc:
            return None
        match = (re.match(r"^/(?:(?:r|u|user)/[^/]+/)?comments/(\w+)", path)
                 or re.match(r"^/gallery/(\w+)", path))
        return match.group(1) if match else None

    def _resolve_reddit_share(self, share_url: str) -> str:
        """
        Follow a short share link (reddit.com/r/<sub>/s/<id>) to its canonical
        post URL without downloading the page body.
        """
        try:
            r = requests.head(
                share_url, headers=REDDIT_HEADERS, cookies=load_cookies(),
                allow_redirects=True, timeout=10
            )
            return r.url  # final URL after all redirects
        except requests.RequestException as e:
            raise ValueError(f"Could not resolve Reddit share URL {share_url}: {e}")

    def _fetch_post(self, post_id: str) -> dict:
        """
        Data of a post from the Reddit API.

        With credentials (src/secrets/reddit.secret) the official OAuth API is
        used; otherwise the public JSON endpoint, which Reddit blocks for most
        server IPs unless the cookies of a logged-in account are sent.
        """
        token = get_oauth_token()
        cookies = None if token else load_cookies()
        for attempt in range(2):
            if token:
                api_url = OAUTH_API.format(post_id)
                headers = {**REDDIT_HEADERS, "Authorization": f"bearer {token}"}
            else:
                api_url = PUBLIC_API.format(post_id)
                headers = REDDIT_HEADERS
            try:
                r = requests.get(api_url, headers=headers, cookies=cookies, timeout=15)
            except requests.RequestException as e:
                raise ValueError(f"Reddit API request failed for post {post_id}: {e}")
            if r.status_code == 401 and token and attempt == 0:
                token = get_oauth_token(force_refresh=True)  # revoked/expired token
                continue
            break

        if r.status_code == 403 and not token and "blocked" in r.text.lower():
            raise ValueError(COOKIES_BLOCKED_HELP if cookies is not None else MISSING_CREDENTIALS_HELP)
        try:
            r.raise_for_status()
            return r.json()[0]["data"]["children"][0]["data"]
        except requests.RequestException as e:
            raise ValueError(f"Reddit API request failed for post {post_id}: {e}")
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ValueError(f"Unexpected Reddit API response structure: {e}")

    def _extract_media_from_post(self, post_id: str) -> list[tuple[str, str]]:
        """
        Return the media of a post (comment links point to their parent post,
        where the media lives). Crossposts use the media of the original post.
        """
        post_data = self._fetch_post(post_id)
        self.title = post_data.get("title") or post_id
        for data in [post_data, *(post_data.get("crosspost_parent_list") or [])]:
            medias = self._medias_from_post_data(data)
            if medias:
                return medias
        raise ValueError(f"No downloadable media found in post {post_id}")

    def _medias_from_post_data(self, data: dict) -> list[tuple[str, str]]:
        """Media of one post, best quality first."""
        # Priority 1 – native Reddit video (v.redd.it)
        reddit_video = ((data.get("secure_media") or data.get("media") or {}).get("reddit_video")) or {}
        if reddit_video.get("hls_url") or reddit_video.get("dash_url"):
            return [(reddit_video.get("hls_url") or reddit_video["dash_url"], STREAM)]
        if data.get("is_video") and "v.redd.it" in data.get("url", ""):
            return [(self._video_playlist(data["url"]), STREAM)]

        # Priority 2 – gallery (several pictures / animations)
        if data.get("is_gallery"):
            medias = self._gallery_medias(data)
            if medias:
                return medias

        # Priority 3 – GIF converted to video by Reddit, then preview variants
        preview = data.get("preview") or {}
        video_preview = preview.get("reddit_video_preview") or {}
        if video_preview.get("hls_url"):
            return [(video_preview["hls_url"], STREAM)]
        try:
            variants = preview["images"][0]["variants"]
            # prefer the explicit mp4 variant; fall back to gif source
            if "mp4" in variants:
                return [(variants["mp4"]["source"]["url"], FILE)]
            if "gif" in variants:
                return [(variants["gif"]["source"]["url"], FILE)]
        except (KeyError, IndexError, TypeError):
            pass

        # Priority 4 – link of the post (image on Reddit's CDN or external site)
        post_url = data.get("url_overridden_by_dest") or data.get("url") or ""
        if not post_url:
            return []
        parsed = urlparse(post_url)
        netloc = (parsed.hostname or "").lower()
        if netloc in MEDIA_HOSTS:
            return [(post_url, FILE)]
        if netloc == "v.redd.it":
            return [(self._video_playlist(post_url), STREAM)]
        if "reddit.com" in netloc or netloc.endswith("redd.it"):
            return []  # text post: the URL is the post itself
        if parsed.path.lower().rsplit(".", 1)[-1] in FILE_EXTENSIONS:
            return [(post_url, FILE)]
        return [(post_url, STREAM)]  # external site (YouTube, Imgur...): yt-dlp

    @staticmethod
    def _gallery_medias(data: dict) -> list[tuple[str, str]]:
        """Media of a gallery, in the order chosen by the author."""
        metadata = data.get("media_metadata") or {}
        items = (data.get("gallery_data") or {}).get("items") or []
        media_ids = [item.get("media_id") for item in items] or list(metadata)
        medias = []
        for media_id in media_ids:
            meta = metadata.get(media_id) or {}
            if meta.get("status", "valid") != "valid":
                continue
            source = meta.get("s") or {}
            url = source.get("mp4") or source.get("gif") or source.get("u")
            if url:
                medias.append((url, FILE))
        return medias

    @staticmethod
    def _video_playlist(url: str) -> str:
        """HLS playlist (video + audio) of a v.redd.it video URL."""
        parsed = urlparse(url)
        if parsed.path.endswith((".m3u8", ".mpd")):
            return url
        video_id = parsed.path.strip("/").split("/")[0]
        return f"https://v.redd.it/{video_id}/HLSPlaylist.m3u8"

    def _ensure_mp4(self, url: str) -> str:
        """For preview.redd.it GIF URLs, rewrite to request mp4 delivery."""
        base = url.split("?")[0]
        if base.endswith(".gif") and "format=mp4" not in url:
            # Strip old query string; the 's' signature becomes invalid anyway
            # when params change, so drop it. Reddit serves unsigned mp4 previews.
            return base + "?format=mp4"
        return url

    def get_extension(self, url: str) -> str:
        """Infer the extension from the url and format settings."""
        if 'format=mp4' in url:
            return 'mp4'
        extension = urlparse(url).path.lower().rsplit('.', 1)[-1]
        if extension == 'jpeg':
            return 'jpg'
        if extension in FILE_EXTENSIONS:
            return extension
        return self.format

    def download_file(self, url: str, output_file: str):
        """Download a file from a URL into a filename.

        :param str url: URL of the file
        :param str output_file: Name of the output file
        """
        response = requests.get(url, headers=REDDIT_HEADERS, stream=True, timeout=60)
        response.raise_for_status()
        total_size = int(response.headers.get("content-length", 0))
        block_size = 1024
        progress_bar = tqdm(total=total_size, unit="B", unit_scale=True, colour="red")

        with open(output_file, "wb") as file:
            for data in response.iter_content(block_size):
                progress_bar.update(len(data))
                file.write(data)

        progress_bar.close()
        log(f"Downloaded {output_file} from {url}", "INFO")
