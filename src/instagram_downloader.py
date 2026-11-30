import os
import re
from instaloader import Post, Instaloader, RateController
from instaloader.exceptions import TooManyRequestsException
from logs import log
from utils import INSTAGRAM_FILENAME, INSTAGRAM_USERNAME
from base_downloader import BaseDownloader
from file_manager import FileManager

SHORTCODE_RE = re.compile(r"instagram\.com/(?:[^/?#]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", re.IGNORECASE)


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
        """Download the post anonymously with yt-dlp (videos and reels)"""
        # Imported here to avoid importing yt-dlp when instaloader is enough
        from youtube_downloader import YoutubeDownloader
        web_dl = YoutubeDownloader(self.url, self.output_path, format=self.format)
        web_dl.download_video()
        self.final_file_name = web_dl.final_file_name
        self.medias_list = web_dl.medias_list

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
