import os
import re
import requests
from instaloader import Post, Instaloader, RateController
from instaloader.exceptions import TooManyRequestsException
from logs import log
from utils import INSTAGRAM_FILENAME, INSTAGRAM_USERNAME
from base_downloader import BaseDownloader
from file_manager import FileManager
from progress import report, yt_dlp_progress_hook, yt_dlp_postprocessor_hook

SHORTCODE_RE = re.compile(r"instagram\.com/(?:[^/?#]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", re.IGNORECASE)
IMAGE_CONTENT_TYPES = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/heic': 'heic'}
# Thumbnail URLs limited to a size, e.g. "stp=dst-jpg_e35_s480x480_tt6"
SIZED_THUMBNAIL_RE = re.compile(r"[_=]s\d+x\d+")


def best_image_url(node: dict) -> str | None:
    """Return the URL of the largest image of a yt-dlp Instagram entry

    yt-dlp exposes the pictures of a post as thumbnails; the ones without a size
    limit in their URL are the full resolution image."""
    thumbnails = [t for t in node.get('thumbnails') or [] if t.get('url')]
    if not thumbnails:
        return node.get('thumbnail')

    def score(item):
        index, thumbnail = item
        area = (thumbnail.get('width') or 0) * (thumbnail.get('height') or 0)
        return (not SIZED_THUMBNAIL_RE.search(thumbnail['url']), area, index)

    return max(enumerate(thumbnails), key=score)[1]['url']


class FailFastRateController(RateController):
    """Rate controller that never blocks a web request for minutes.

    Instaloader's default controller sleeps up to ~11 minutes on HTTP 429,
    which would hang the HTTP request: fail fast and let the caller fall back."""

    def sleep(self, secs: float):
        super().sleep(min(secs, 2))

    def handle_429(self, query_type: str) -> None:
        raise TooManyRequestsException(f"Instagram rate limit reached ({query_type})")


class InstagramDownloader(BaseDownloader):
    """Class to download instagram posts, reels and carousels

    Instaloader (with the saved session) is tried first; when Instagram refuses
    the request (rate limit, flagged session, private API change...), the post is
    downloaded anonymously with yt-dlp instead.

    :param str url: URL of the instagram post
    :param str output_path: Path to save the downloaded media
    :param str format: Format to convert the media to
    :param str final_file_name: Final name of the downloaded file
    :param list[str] medias_list: List of media files downloaded in a carousel
    """
    def __init__(self, url: str, output_path: str, format: str ='mp4') -> None:
        """Initialize the InstagramDownloader class

        :param str url: URL of the instagram post
        :param str output_path: Path to save the downloaded media
        :param str format: Format to convert the media to

        :return: None"""
        super().__init__(url, output_path, format)

        self.loader = Instaloader(
            quiet=True,
            max_connection_attempts=1,
            request_timeout=30,
            rate_controller=lambda ctx: FailFastRateController(ctx),
        )
        try:
            self.loader.load_session_from_file(INSTAGRAM_USERNAME, INSTAGRAM_FILENAME if INSTAGRAM_FILENAME else None)
        except (FileNotFoundError, OSError) as e:
            log(f"Instagram session could not be loaded ({e}), using anonymous access.", "WARNING")

        self.final_file_name: str
        self.medias_list: list[str] = []

    def get_shortcode(self) -> str:
        """Extract the post shortcode from the URL

        :return: The shortcode of the post
        :rtype: str
        :raises ValueError: If the URL is not an Instagram post/reel URL"""
        match = SHORTCODE_RE.search(self.url)
        if not match:
            raise ValueError(f"Unsupported Instagram URL: {self.url}")
        return match.group(1)

    def download(self):
        """Download the instagram post (instaloader first, yt-dlp as fallback)"""
        shortcode = self.get_shortcode()
        report('Fetching media information')
        try:
            post = Post.from_shortcode(self.loader.context, shortcode)
            if post.typename == 'GraphSidecar':
                self.download_sidecar(post)
            elif post.is_video:
                self.download_video(post)
            else:
                self.download_image(post)
        except Exception as e:
            log(f"Instaloader failed for {shortcode} ({e}), falling back to yt-dlp.", "WARNING")
            self.download_with_yt_dlp()

    def download_with_yt_dlp(self):
        """Download the post anonymously with yt-dlp

        Videos and reels are downloaded like any other yt-dlp media; posts
        containing pictures (photos, carousels) go through download_post_with_yt_dlp."""
        # Imported here to avoid importing yt-dlp when instaloader is enough
        from yt_dlp.utils import DownloadError
        from youtube_downloader import YoutubeDownloader
        web_dl = YoutubeDownloader(self.url, self.output_path, format=self.format)
        try:
            web_dl.download_video()
        except DownloadError as e:
            if 'no video' not in str(e).lower():
                raise
            log(f"No video in {self.url}, downloading its pictures with yt-dlp.", "INFO")
            self.download_post_with_yt_dlp()
            return
        self.final_file_name = web_dl.final_file_name
        self.medias_list = web_dl.medias_list

    def download_post_with_yt_dlp(self):
        """Download every picture/video of a post (photo or carousel) with yt-dlp"""
        from yt_dlp import YoutubeDL
        from youtube_downloader import YoutubeDownloader, get_js_runtimes
        shortcode = self.get_shortcode()
        ydl_opts = {
            'format': 'bestvideo+bestaudio/best',
            'outtmpl': os.path.join(self.output_path, f'{shortcode}_%(playlist_index|1)s.%(ext)s'),
            'ignore_no_formats_error': True,
            'quiet': True,
            'js_runtimes': get_js_runtimes(),
            'progress_hooks': [yt_dlp_progress_hook],
            'postprocessor_hooks': [yt_dlp_postprocessor_hook],
        }
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(self.url, download=False)
            if not info:
                raise ValueError(f"Could not extract information from {self.url}")
            nodes = [n for n in info.get('entries') or [] if n] if info.get('entries') is not None else [info]
            for index, node in enumerate(nodes, start=1):
                report('Downloading', detail=f"{index}/{len(nodes)}" if len(nodes) > 1 else '')
                if node.get('formats'):
                    node = ydl.process_ie_result(node, download=True)
                    self.final_file_name = YoutubeDownloader.get_downloaded_path(ydl, node)
                    extension = self.final_file_name.rsplit('.', 1)[1]
                else:
                    image_url = best_image_url(node)
                    if not image_url:
                        continue
                    extension = self.save_image(image_url, f"{shortcode}_{index}", node.get('http_headers'))
                self.convert_file(extension)
                self.medias_list.append(self.final_file_name)

        if not self.medias_list:
            raise ValueError(f"No media found in Instagram post {shortcode}")
        if len(self.medias_list) > 1:
            file_manager = FileManager(self.medias_list, self.output_path, shortcode)
            file_manager.make_archive()
            self.final_file_name = file_manager.zip_final_filename
        else:
            self.final_file_name = self.medias_list[0]
            self.medias_list = []

    def save_image(self, image_url: str, file_name: str, headers: dict | None = None) -> str:
        """Download an image from the Instagram CDN into final_file_name

        :return: Extension of the saved image"""
        response = requests.get(image_url, headers=headers or {}, timeout=60)
        response.raise_for_status()
        content_type = response.headers.get('Content-Type', '').split(';')[0].strip()
        extension = IMAGE_CONTENT_TYPES.get(content_type, 'jpg')
        self.generate_file_name(file_name, extension)
        with open(self.final_file_name, 'wb') as file:
            file.write(response.content)
        return extension

    def download_video(self, post: Post):
        """Download the video from the instagram post

        :param Post post: The instagram post object"""
        self.download_file(post.video_url, post.shortcode, post.date_utc, 'mp4')

    def download_image(self, post: Post):
        """Download the image from the instagram post

        :param Post post: The instagram post object"""
        self.download_file(post.url, post.shortcode, post.date_utc, 'jpg')

    def download_sidecar(self, post: Post):
        """Download every media of a carousel post and zip them

        :param Post post: The instagram post object"""
        for index, node in enumerate(post.get_sidecar_nodes(), start=1):
            report('Downloading', detail=f"media {index}")
            if node.is_video:
                self.download_file(node.video_url, f"{post.shortcode}_{index}", post.date_utc, 'mp4')
            else:
                self.download_file(node.display_url, f"{post.shortcode}_{index}", post.date_utc, 'jpg')
            self.medias_list.append(self.final_file_name)

        if not self.medias_list:
            raise ValueError(f"No media found in Instagram post {post.shortcode}")
        file_manager = FileManager(self.medias_list, self.output_path, post.shortcode)
        file_manager.make_archive()
        self.final_file_name = file_manager.zip_final_filename

    def download_file(self, file_url: str, file_name: str, date, extension: str):
        """Download a media file from the URL, then convert it to the requested format

        :param str file_url: URL of the media file
        :param str file_name: Base name of the media file
        :param datetime date: Date of the post (used for the file timestamp)
        :param str extension: Extension of the media file served by Instagram"""
        self.generate_file_name(file_name, extension)
        log(f"Downloading {self.final_file_name} from {file_url}", "INFO")
        report('Downloading')
        base_path = self.final_file_name.rsplit(".", 1)[0]
        self.loader.download_pic(base_path, file_url, date)
        if not os.path.exists(self.final_file_name):
            # Instaloader picks the extension from the CDN URL (e.g. .webp, .heic)
            directory, prefix = os.path.split(base_path)
            candidates = sorted(f for f in os.listdir(directory or '.') if f.startswith(prefix + '.'))
            if not candidates:
                raise FileNotFoundError(f"Instagram media was not saved to {self.final_file_name}")
            self.final_file_name = os.path.join(directory, candidates[0])
            extension = candidates[0].rsplit('.', 1)[1]
        self.convert_file(extension)
