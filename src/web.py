import os
from urllib.parse import urlparse
from logs import log
from youtube_downloader import YoutubeDownloader
from instagram_downloader import InstagramDownloader
from twitter_downloader import TwitterDownloader
from reddit_downloader import RedditDownloader
from spotify_downloader import SpotifyDownloader

YOUTUBE_DOMAINS = ('youtube.com', 'youtu.be', 'tiktok.com')
REDDIT_DOMAINS = ('reddit.com', 'redd.it')
TWITTER_DOMAINS = ('twitter.com', 'x.com')
INSTAGRAM_DOMAINS = ('instagram.com',)
SPOTIFY_DOMAINS = ('spotify.com', 'spotify.link')
SOUNDCLOUD_DOMAINS = ('soundcloud.com',)


def get_hostname(url: str) -> str:
    """Return the lower-cased hostname of an URL (scheme optional).

    :param str url: The URL to parse
    :return: The hostname, or an empty string if it cannot be parsed
    :rtype: str"""
    url = url.strip()
    if '://' not in url:
        url = 'https://' + url
    try:
        return (urlparse(url).hostname or '').lower()
    except ValueError:
        return ''


def host_matches(hostname: str, domains: tuple[str, ...]) -> bool:
    """True when hostname is one of the domains or one of their subdomains."""
    return any(hostname == d or hostname.endswith('.' + d) for d in domains)


class WebDownloader:
    def __init__(self, url, format, resolution='best', codec='best'):
        self.url = url
        self.format = format
        self.resolution = resolution
        self.codec = codec
        
        self.filename: str
        self.medias_list: list[str] = []
        self.warnings: list[str] = []
        self.output_path = os.path.join(os.path.dirname(__file__), 'output')

    def setup_download(self):
        log(self.url, "DEBUG")
        hostname = get_hostname(self.url)
        log(hostname, "DEBUG")
        try:
            if host_matches(hostname, YOUTUBE_DOMAINS):
                web_dl = YoutubeDownloader(self.url, self.output_path, format=self.format, resolution=self.resolution, codec=self.codec)
                web_dl.download()
            elif host_matches(hostname, REDDIT_DOMAINS):
                web_dl = RedditDownloader(self.url, self.output_path, format=self.format)
                web_dl.download()
            elif host_matches(hostname, TWITTER_DOMAINS):
                web_dl = TwitterDownloader(self.url, self.output_path, format=self.format)
                web_dl.download()
            elif host_matches(hostname, INSTAGRAM_DOMAINS):
                web_dl = InstagramDownloader(self.url, self.output_path, format=self.format)
                web_dl.download()
            elif host_matches(hostname, SPOTIFY_DOMAINS):
                web_dl = SpotifyDownloader(self.url, self.output_path, format=self.format)
                web_dl.download()
            elif host_matches(hostname, SOUNDCLOUD_DOMAINS):
                web_dl = YoutubeDownloader(self.url, self.output_path, format=self.format)
                web_dl.download()
            else:
                return None
            self.filename = web_dl.final_file_name
            self.medias_list = web_dl.medias_list
            self.warnings = list(getattr(web_dl, 'warnings', []))
            return True
        except Exception as e:
            log(f"Server error during download: {e}", level="CRITICAL")
            return None
