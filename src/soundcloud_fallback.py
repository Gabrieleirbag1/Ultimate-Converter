"""Find on YouTube the SoundCloud tracks that cannot be downloaded from SoundCloud.

Some tracks (mostly from major labels) are only streamed with DRM on SoundCloud:
yt-dlp cannot download them. Their metadata (artist, title, duration) is still
public, so the same track is searched on YouTube, like spotdl does for Spotify.
A result is kept only when its duration and title match, so that a remix, a
"slowed + reverb" edit or a one hour loop is never taken for the original.
"""
import re

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from logs import log

SEARCH_RESULTS = 5
MAX_DURATION_GAP = 7  # seconds, or 3% of the duration for long tracks
UNWANTED_VERSIONS = (
    'slowed', 'reverb', 'sped up', 'speed up', 'nightcore', '8d', 'hour', 'loop',
    'karaoke', 'instrumental', 'cover', 'remix', 'live', 'acoustic', 'bass boosted',
)
QUIET_OPTIONS = {'quiet': True, 'no_warnings': True}


def is_drm_error(error: Exception) -> bool:
    """True when yt-dlp failed because the media is only streamed with DRM"""
    return 'DRM protected' in str(error)


def missing_tracks(set_url: str, downloaded_ids: set[str]) -> list[str]:
    """URLs of the tracks of a SoundCloud set that were not downloaded

    :param str set_url: URL of the set (playlist)
    :param set[str] downloaded_ids: SoundCloud ids of the downloaded tracks
    :return: URLs of the other tracks, in the order of the set
    :rtype: list[str]"""
    try:
        with YoutubeDL({**QUIET_OPTIONS, 'extract_flat': 'in_playlist'}) as ydl:
            info = ydl.extract_info(set_url, download=False)
    except DownloadError as e:
        log(f"Could not list the tracks of {set_url}: {e}", "WARNING")
        return []
    entries = (info or {}).get('entries') or []
    return [
        entry['url'] for entry in entries
        if entry and entry.get('url') and str(entry.get('id')) not in downloaded_ids
    ]


def track_metadata(track_url: str) -> dict | None:
    """Artist, title and duration of a SoundCloud track, read without its (protected) streams

    :return: The yt-dlp info dict, or None when the track cannot be read (private, deleted...)
    :rtype: dict | None"""
    try:
        with YoutubeDL({**QUIET_OPTIONS, 'ignore_no_formats_error': True, 'noplaylist': True}) as ydl:
            info = ydl.extract_info(track_url, download=False)
    except DownloadError as e:
        log(f"Could not read the metadata of {track_url}: {e}", "WARNING")
        return None
    if not info or not info.get('title'):
        return None
    return info


def track_artist(track: dict) -> str:
    return track.get('artist') or track.get('uploader') or ''


def track_name(track: dict) -> str:
    """``Artist - Title`` (only the title when it already contains the artist)"""
    title, artist = track.get('track') or track['title'], track_artist(track)
    if not artist or normalize(artist) in normalize(title):
        return title
    return f"{artist} - {title}"


def normalize(text: str) -> str:
    """Lower-case words only, to compare titles written differently"""
    return ' '.join(re.findall(r'\w+', text.lower()))


def core_title(title: str) -> str:
    """Title without its ``(feat. X)``, ``[Prod. Y]``... parts"""
    title = re.sub(r'[(\[].*?[)\]]', ' ', title)
    title = re.split(r'\s(?:feat|ft|prod)\.?\s', title, flags=re.IGNORECASE)[0]
    return normalize(title)


def is_match(track: dict, result: dict) -> bool:
    """True when a YouTube search result is the same recording as the SoundCloud track"""
    expected, duration = track.get('duration'), result.get('duration')
    if not expected or not duration:
        return False
    if abs(duration - expected) > max(MAX_DURATION_GAP, expected * 0.03):
        return False

    result_title = normalize(result.get('title') or '')
    wanted_title = core_title(track.get('track') or track['title'])
    if not wanted_title or wanted_title not in result_title:
        return False

    original = normalize(track['title'])
    for version in UNWANTED_VERSIONS:
        pattern = rf'\b{version}\b'
        if re.search(pattern, result_title) and not re.search(pattern, original):
            return False
    return True


def find_on_youtube(track: dict) -> dict | None:
    """Search the track on YouTube

    :param dict track: Metadata of the SoundCloud track (see :func:`track_metadata`)
    :return: The first matching search result (with ``url`` and ``title``), or None
    :rtype: dict | None"""
    query = track_name(track)
    try:
        with YoutubeDL({**QUIET_OPTIONS, 'extract_flat': True}) as ydl:
            results = ydl.extract_info(f"ytsearch{SEARCH_RESULTS}:{query}", download=False)
    except DownloadError as e:
        log(f"YouTube search failed for {query}: {e}", "WARNING")
        return None
    for result in (results or {}).get('entries') or []:
        if result and result.get('url') and is_match(track, result):
            log(f"{query} found on YouTube: {result.get('title')} ({result['url']})", "INFO")
            return result
    log(f"{query} not found on YouTube", "INFO")
    return None
