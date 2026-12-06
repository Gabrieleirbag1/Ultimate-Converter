import os
import time
import re
from urllib.parse import urlparse
from yt_dlp import YoutubeDL
from logs import log
from converter import ClassicConverter
from base_downloader import BaseDownloader
from file_manager import FileManager
from progress import report, yt_dlp_progress_hook, yt_dlp_postprocessor_hook


def get_js_runtimes() -> dict:
    """JavaScript runtime used by yt-dlp to solve YouTube challenges.

    The ``deno`` PyPI package ships the binary inside the virtualenv, which is
    not on the PATH under mod_wsgi: give yt-dlp its absolute path."""
    try:
        import deno
        return {'deno': {'path': deno.find_deno_bin()}}
    except Exception:
        return {'deno': {}}  # fall back to a deno found on the PATH


def progress_options() -> dict:
    """yt-dlp options reporting the download progress to the current job"""
    return {
        'progress_hooks': [yt_dlp_progress_hook],
        'postprocessor_hooks': [yt_dlp_postprocessor_hook],
    }

class YoutubeDownloader(BaseDownloader):
    """Class to download youtube videos and playlists
    
    :param str url: URL of the youtube video or playlist
    :param str output_path: Path to save the downloaded media
    :param str quality: Quality of the video
    :param str media: Type of media to download
    :param str format: Format to convert the media to
    :param str final_file_name: Final name of the downloaded file
    :param list[str] medias_list: List of media files downloaded in a playlist
    """
    def __init__(self, url: str, output_path: str, quality: str ='highest', media: str ='video', format: str ='mp4', resolution: str ='best', codec: str ='best') -> None:
        """Initialize the YoutubeDownloader class
        
        :param str url: URL of the youtube video or playlist
        :param str output_path: Path to save the downloaded media
        :param str quality: Quality of the video
        :param str media: Type of media to download
        :param str format: Format to convert the media to
        :param str resolution: Resolution of the video
        :param str codec: Codec of the video
        
        :return: None"""
        super().__init__(url, output_path, format)
        self.quality = quality
        self.media = media
        self.resolution = resolution
        self.codec = codec

        self.final_file_name: str
        self.medias_list: list[str] = []

    def get_yt_dlp_format(self) -> str:
        """Generate yt-dlp format string based on user parameters

        Resolution and codec are preferences: when no stream matches them,
        yt-dlp falls back to the best available streams instead of failing."""
        filters = ''

        if getattr(self, 'resolution', 'best') != 'best':
            filters += f"[height<={self.resolution}]"

        if getattr(self, 'codec', 'best') != 'best':
            filters += f"[vcodec^={self.codec}]"

        if not filters:
            return "bestvideo+bestaudio/best"
        return f"bestvideo{filters}+bestaudio/best{filters}/bestvideo+bestaudio/best"

    def is_playlist(self) -> bool:
        """True when the URL points to a playlist rather than a single media.

        SoundCloud playlists are "sets" (``/<user>/sets/<name>``): only the path
        is checked, so a track opened from a set (``?in=<user>/sets/<name>``) or
        whose slug contains "playlist" stays a single track."""
        url = self.url.strip()
        try:
            parsed = urlparse(url if '://' in url else 'https://' + url)
            hostname = (parsed.hostname or '').lower()
        except ValueError:
            return 'playlist' in self.url
        if hostname == 'soundcloud.com' or hostname.endswith('.soundcloud.com'):
            return '/sets/' in parsed.path
        return 'playlist' in self.url

    def download(self):
        """Download the youtube video or playlist"""
        if self.is_playlist():
            self.download_playlist()
        else:
            self.download_video()

    def convert_file(self, extension: str):
        """Convert the downloaded file to a different format

        :param str extension: Extension of the downloaded file"""
        file_path = os.path.join(self.output_path, self.final_file_name)
        if self.format != extension or 'tiktok.com' in self.url:
            converter = ClassicConverter(file_path, self.format)
            if not converter.convert():
                log(f"Error converting file: {self.final_file_name}", "ERROR")
                raise RuntimeError(f"Could not convert {os.path.basename(self.final_file_name)} to {self.format}")
            if os.path.exists(self.final_file_name):
                os.remove(self.final_file_name)
            self.final_file_name = converter.output_file

    @staticmethod
    def get_downloaded_path(ydl: YoutubeDL, info: dict) -> str:
        """Return the real path of a downloaded entry.

        yt-dlp reports the final file (after merging video+audio) in
        ``requested_downloads``; ``prepare_filename`` is only a fallback.

        :param YoutubeDL ydl: The yt-dlp instance used for the download
        :param dict info: The info dict of the downloaded entry
        :return: Path of the downloaded file
        :rtype: str"""
        for download in reversed(info.get('requested_downloads') or []):
            filepath = download.get('filepath')
            if filepath:
                return filepath
        return ydl.prepare_filename(info)

    def download_video(self):
        """Download a single youtube video"""
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        ydl_opts = {
            'format': self.get_yt_dlp_format(),
            # playlist_index is only set for multi-media posts (e.g. Twitter/X)
            'outtmpl': os.path.join(self.output_path, f'%(title).80s_{timestamp}%(playlist_index&_{{}}|)s.%(ext)s'),
            'noplaylist': True,
            'js_runtimes': get_js_runtimes(),
            **progress_options(),
        }

        report('Fetching media information')

        with YoutubeDL(ydl_opts) as ydl:
            info_dict = ydl.extract_info(self.url, download=True)
            if not info_dict:
                raise ValueError(f"Could not extract information from {self.url}")
            if info_dict.get('entries') is not None:
                # Some extractors (e.g. Twitter/X) wrap a post in a playlist,
                # even when it only contains one video.
                paths = [self.get_downloaded_path(ydl, entry) for entry in info_dict['entries'] if entry]
            else:
                paths = [self.get_downloaded_path(ydl, info_dict)]

        if not paths:
            raise ValueError(f"No media could be downloaded from {self.url}")

        for index, path in enumerate(paths, start=1):
            report('Converting', detail=f"{index}/{len(paths)}" if len(paths) > 1 else '')
            self.final_file_name = path
            self.convert_file(path.rsplit('.', 1)[1])
            self.medias_list.append(self.final_file_name)

        if len(self.medias_list) > 1:
            title = re.sub(r'[|:*?"<>\\/]', '_', info_dict.get('title') or 'media')[:80]
            file_manager = FileManager(self.medias_list, self.output_path, f"{title}_{timestamp}")
            file_manager.make_archive()
            self.final_file_name = file_manager.zip_final_filename
        else:
            self.medias_list = []
        log(f"Downloaded {self.final_file_name} in {self.media} media with {self.quality} quality", "INFO")

    def download_playlist(self):
        """Download a youtube playlist"""
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        ydl_opts = {
            'format': self.get_yt_dlp_format(),
            'outtmpl': os.path.join(self.output_path, f'%(playlist).80s_{timestamp}/%(title).80s.%(ext)s'),
            'ignoreerrors': True,
            'js_runtimes': get_js_runtimes(),
            **progress_options(),
        }

        report('Fetching playlist information')

        download_dirs = set()
        with YoutubeDL(ydl_opts) as ydl:
            info_dict = ydl.extract_info(self.url, download=True)
            if not info_dict:
                raise ValueError(f"Could not extract playlist information from {self.url}")
            all_entries = list(info_dict.get('entries') or [])
            entries = [entry for entry in all_entries if entry]
            for index, entry in enumerate(entries, start=1):
                # Unavailable / private videos (None) were skipped by ignoreerrors
                report('Converting', detail=f"{index}/{len(entries)}")
                log(f"Downloading {entry.get('title')}", "INFO")
                self.final_file_name = self.get_downloaded_path(ydl, entry)
                download_dirs.add(os.path.dirname(self.final_file_name))
                yt_dl_extension = self.final_file_name.rsplit('.', 1)[1]
                log(f"Final file name: {self.final_file_name}", "DEBUG")
                self.convert_file(yt_dl_extension)
                self.medias_list.append(self.final_file_name)
                log(self.medias_list, "DEBUG")

        if not self.medias_list:
            raise ValueError(f"No media could be downloaded from playlist {self.url}")

        skipped = len(all_entries) - len(entries)
        if skipped:
            # e.g. SoundCloud tracks only streamed with DRM, private or geo-blocked videos
            log(f"{skipped}/{len(all_entries)} entries of {self.url} could not be downloaded", "WARNING")
            self.warnings.append(
                f"{skipped} of the {len(all_entries)} items of the playlist could not be downloaded "
                "(DRM protected, private or unavailable) and are missing from the archive."
            )

        playlist_title = re.sub(r'[|:*?"<>\\/]', '_', info_dict.get('title') or 'playlist')
        file_manager = FileManager(self.medias_list, self.output_path, playlist_title)
        file_manager.make_archive()
        self.final_file_name = file_manager.zip_final_filename
        download_dirs.add(os.path.join(self.output_path, f"{playlist_title}_{timestamp}"))
        for directory in download_dirs:
            if os.path.isdir(directory) and os.path.abspath(directory) != os.path.abspath(self.output_path):
                try:
                    os.rmdir(directory)
                except OSError:
                    log(f"Could not remove playlist directory {directory}", "WARNING")
        log(f"Downloaded playlist: {info_dict.get('title')}", "INFO")
