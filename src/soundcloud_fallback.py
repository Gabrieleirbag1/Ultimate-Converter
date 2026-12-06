"""Find on YouTube the SoundCloud tracks that cannot be downloaded from SoundCloud.

Some tracks (mostly from major labels) are only streamed with DRM on SoundCloud,
others (SoundCloud Go+) only as a 30 seconds preview without an account: yt-dlp
cannot download them in full. Their metadata (artist, title, duration) is still
public, so the same track is searched on YouTube, like spotdl does for Spotify.
A result is kept only when its duration and title match, so that a remix, a
"slowed + reverb" edit or a one hour loop is never taken for the original.
"""
import re
from difflib import SequenceMatcher

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from logs import log

SEARCH_RESULTS = 5
MAX_DURATION_GAP = 7  # seconds, or 3% of the duration for long tracks
UNWANTED_VERSIONS = (
    'slowed', 'reverb', 'sped up', 'speed up', 'nightcore', '8d', 'hour', 'loop',
    'karaoke', 'instrumental', 'cover', 'remix', 'live', 'acoustic', 'bass boosted',
)
MAX_PREVIEW_MATCH_DURATION = 20 * 60  # seconds
MIN_WORD_SIMILARITY = 0.8  # "flamin" and "flaming" are the same word
QUIET_OPTIONS = {'quiet': True, 'no_warnings': True}

# yt-dlp format of SoundCloud downloads: a track only available as a 30 seconds
# preview fails ("Requested format is not available") instead of being cut
FULL_TRACK_FORMAT = 'bestaudio[format_id!*=preview]/best[format_id!*=preview]'


def is_unavailable_error(error: Exception) -> bool:
    """True when yt-dlp failed because the track is DRM protected or only a preview"""
    message = str(error)
    return 'DRM protected' in message or 'Requested format is not available' in message


def is_preview_format(info_format: dict) -> bool:
    return 'preview' in (info_format.get('format_id') or '').split('_')


def is_preview_only(track: dict) -> bool:
    """True when SoundCloud only gives a 30 seconds preview of the track (SoundCloud Go+)

    The ``duration`` of such a track is the duration of its preview."""
    formats = track.get('formats') or []
    return bool(formats) and all(is_preview_format(f) for f in formats)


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


def similar_words(word: str, other: str) -> bool:
    return SequenceMatcher(None, word, other).ratio() >= MIN_WORD_SIMILARITY


def title_matches(wanted: str, result_title: str) -> bool:
    """True when every word of the wanted (normalized) title is in the result title,
    give or take a few letters ("Flamin' Hot Cheetos" is "Flaming Hot Cheetos")"""
    result_words = result_title.split()
    return bool(wanted) and all(
        any(similar_words(word, other) for other in result_words) for word in wanted.split()
    )


def is_match(track: dict, result: dict) -> bool:
    """True when a YouTube search result is the same recording as the SoundCloud track

    The durations must match. For a preview only track, whose real duration is
    unknown, the artist must be in the title or channel of the result instead."""
    expected, duration = track.get('duration'), result.get('duration')
    if not expected or not duration:
        return False
    result_title = normalize(result.get('title') or '')
    if is_preview_only(track):
        artist = normalize(track_artist(track))
        channel = normalize(result.get('channel') or result.get('uploader') or '')
        if not artist or (artist not in result_title and artist not in channel):
            return False
        if not expected + MAX_DURATION_GAP < duration < MAX_PREVIEW_MATCH_DURATION:
            return False
    elif abs(duration - expected) > max(MAX_DURATION_GAP, expected * 0.03):
        return False

    wanted_title = core_title(track.get('track') or track['title'])
    if not title_matches(wanted_title, result_title):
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
    matches = [
        result for result in (results or {}).get('entries') or []
        if result and result.get('url') and is_match(track, result)
    ]
    if not matches:
        log(f"{query} not found on YouTube", "INFO")
        return None
    best = matches[0]
    if is_preview_only(track):
        # The real duration is unknown: take the duration shared by most results
        # (a cut lyrics video or a live session is usually alone), then the rank
        best = max(matches, key=lambda result: sum(
            abs(result['duration'] - other['duration']) <= MAX_DURATION_GAP for other in matches
        ))
    log(f"{query} found on YouTube: {best.get('title')} ({best['url']})", "INFO")
    return best
