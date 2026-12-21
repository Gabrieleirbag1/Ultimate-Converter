import os
import shutil
import subprocess
import uuid
import re
import threading
import time
from logs import log
from converter import ClassicConverter
from file_manager import FileManager
from utils import SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, SPOTDL_IMAGE
from progress import current, report

# YouTube randomly answers "Sign in to confirm you're not a bot" to the
# server's IP (about 1 request in 4-5): spotdl then skips the song. Running
# spotdl again on the same directory only fetches the missing songs.
SPOTDL_ATTEMPTS = 3
SPOTDL_RETRY_DELAY = 15  # seconds

class SpotifyDownloader:
    def __init__(self, url, output_path, format):
        self.url = url
        self.output_path = output_path
        self.format = format
        self.final_file_name: str = ""
        self.medias_list: list[str] = []
        self.media_title: str = ""
        self.unique_dir: str = ""
        self.bitrate = "320k"

    def download(self):
        self.check_spotify_type()
        if not SPOTIFY_CLIENT_ID or not SPOTIFY_CLIENT_SECRET:
            raise ValueError("Spotify credentials are missing: fill CLIENT_ID and CLIENT_SECRET in src/secrets/spotify.secret")
        self.create_unique_directory()
        script_dir_name = os.path.dirname(os.path.realpath(__file__))
        command = [
            'docker', 'run', '--rm',
            '-v', f"{script_dir_name}:{script_dir_name}",
            '-w', script_dir_name,
            SPOTDL_IMAGE,
            'download',
            self.url,
            '--output', self.unique_dir,
            '--bitrate', self.bitrate,
            '--format', 'mp3',
            # spotdl (4.5.2 and later) defaults to an unofficial web-player client that
            # ignores the credentials and fails intermittently ("Failed to
            # complete request"): use the official Web API with our app keys.
            '--use-official-api',
            '--client-id', SPOTIFY_CLIENT_ID,
            '--client-secret', SPOTIFY_CLIENT_SECRET,
            # Songs that failed (e.g. YouTube bot check) are listed there: spotdl
            # still exits with 0 for them. Outside unique_dir, which only holds media.
            '--save-errors', self.errors_file,
        ]

        report('Downloading')
        stop_watching = self.watch_downloaded_songs()
        try:
            try:
                output = self.run_spotdl(command)
            finally:
                stop_watching.set()
                self.remove_errors_file()
            log(f"Downloaded successfully to {self.unique_dir}", "INFO")

            if self.type == 'track':
                self.set_final_file_name_for_track()
                if not self.final_file_name:
                    raise FileNotFoundError(f"spotdl did not produce any file for {self.url}")
                self.final_file_name = self.move_to_output(self.final_file_name)
                self.final_file_name = self.convert_file(self.final_file_name, os.path.basename(self.final_file_name.rsplit('.', 1)[1]))
            else:
                self.set_medias_list_for_album_or_playlist(output)
                if not self.medias_list:
                    raise FileNotFoundError(f"spotdl did not produce any file for {self.url}")
                self.create_zip_for_album_or_playlist()
        except subprocess.CalledProcessError as e:
            log(f"Error during download: {e}", "ERROR")
            # Safely decode stderr with error handling
            stderr_output = e.stderr.decode('utf-8', errors='replace') if e.stderr else "No stderr output"
            log(f"Error output: {stderr_output}", "ERROR")
            raise RuntimeError(f"spotdl failed for {self.url}") from e
        finally:
            # The temporary directory is empty once the media were moved/zipped
            self.remove_unique_directory()

    @property
    def errors_file(self) -> str:
        return f"{self.unique_dir}.errors"

    def remove_errors_file(self):
        try:
            os.remove(self.errors_file)
        except OSError:
            pass

    def spotdl_errors(self) -> str:
        """Errors spotdl reported for the songs of its last run (empty if none)"""
        try:
            with open(self.errors_file, encoding='utf-8', errors='replace') as f:
                lines = f.read().splitlines()
        except OSError:
            return ""
        # spotdl writes a timestamp line before the errors
        return "; ".join(line.strip() for line in lines
                         if line.strip() and not re.fullmatch(r'[\d-]+', line.strip()))

    def run_spotdl(self, command: list[str]) -> str:
        """Run spotdl, again if a song failed, and return its decoded output

        spotdl skips the songs already in the output directory, so a new run
        only downloads the missing ones. The last run's failure is kept: a
        CalledProcessError is raised, missing songs are left to the caller.

        :param list[str] command: The docker command running spotdl
        :return: The output of all the runs
        :rtype: str"""
        outputs = []
        for attempt in range(1, SPOTDL_ATTEMPTS + 1):
            self.remove_errors_file()
            try:
                # Use bytes mode instead of text mode to avoid encoding issues
                result = subprocess.run(command, check=True, capture_output=True, text=False)
            except subprocess.CalledProcessError as e:
                if attempt == SPOTDL_ATTEMPTS:
                    raise
                error = f"spotdl exited with {e.returncode}"
            else:
                # Safely decode output with error handling
                output = result.stdout.decode('utf-8', errors='replace')
                log(output, "DEBUG")
                outputs.append(output)
                error = self.spotdl_errors()
                if not error or attempt == SPOTDL_ATTEMPTS:
                    if error:
                        log(f"spotdl could not download every song of {self.url}: {error}", "WARNING")
                    break
            log(f"spotdl attempt {attempt}/{SPOTDL_ATTEMPTS} failed for {self.url}, "
                f"retrying in {SPOTDL_RETRY_DELAY}s: {error}", "WARNING")
            time.sleep(SPOTDL_RETRY_DELAY)
        return "\n".join(outputs)

    def count_downloaded_songs(self) -> int:
        """Number of songs spotdl has finished writing in the temporary directory"""
        try:
            return sum(1 for f in os.listdir(self.unique_dir) if f.endswith('.mp3'))
        except OSError:
            return 0

    def watch_downloaded_songs(self, interval: float = 1.0) -> threading.Event:
        """Show the number of downloaded songs while spotdl runs

        spotdl only prints the size of an album/playlist when it is done, so the
        progress can only count the songs already downloaded.

        :param float interval: Seconds between two checks of the temporary directory
        :return: Event to set to stop watching
        :rtype: threading.Event"""
        stop = threading.Event()
        job = current()
        if job is None or self.type == 'track':
            return stop

        def watch():
            while not stop.wait(interval):
                count = self.count_downloaded_songs()
                if count:
                    job.update(detail=f"{count} song{'s' if count > 1 else ''} downloaded")

        threading.Thread(target=watch, daemon=True).start()
        return stop

    def move_to_output(self, file_path: str) -> str:
        """Move a downloaded file from the temporary directory to the output folder

        :param str file_path: Path of the downloaded file
        :return: The new path of the file
        :rtype: str"""
        base_name, extension = os.path.splitext(os.path.basename(file_path))
        destination = os.path.join(self.output_path, f"{base_name}{extension}")
        counter = 1
        while os.path.exists(destination):
            destination = os.path.join(self.output_path, f"{base_name}_{counter}{extension}")
            counter += 1
        shutil.move(file_path, destination)
        return destination

    def convert_file(self, file_path, extension):
        if self.format != extension:
            report('Converting')
            converter = ClassicConverter(file_path, self.format)
            if not converter.convert():
                log(f"Error converting file: {file_path}", "ERROR")
                raise RuntimeError(f"Could not convert {os.path.basename(file_path)} to {self.format}")
            if os.path.exists(file_path):
                os.remove(file_path)
            return converter.output_file
        return file_path

    def check_spotify_type(self):
        if 'track' in self.url:
            self.type = 'track'
        elif 'album' in self.url:
            self.type = 'album'
        elif 'playlist' in self.url:
            self.type = 'playlist'
        else:
            raise ValueError("Unsupported Spotify URL type")

    def create_unique_directory(self):
        unique_id = str(uuid.uuid4())
        self.unique_dir = os.path.join(self.output_path, unique_id)
        os.makedirs(self.unique_dir, exist_ok=True)

    def remove_unique_directory(self):
        try:
            os.rmdir(self.unique_dir)
        except OSError:
            pass

    def set_final_file_name_for_track(self):
        files = os.listdir(self.unique_dir)
        if files:
            self.final_file_name = os.path.join(self.unique_dir, files[0])
            log(f"Final file name: {self.final_file_name}", "WARNING")
        else:
            log("No files found in the download directory.", "ERROR")

    def set_medias_list_for_album_or_playlist(self, output):
        self.medias_list = []
        for file in os.listdir(self.unique_dir):
            # Clean the filename before processing
            clean_file = file
            try:
                # Test if the filename can be properly encoded
                clean_file.encode('utf-8')
            except UnicodeEncodeError:
                # Replace problematic characters in the filename
                clean_file = ''.join(c if ord(c) < 0xD800 or ord(c) > 0xDFFF else '_' for c in file)
                old_path = os.path.join(self.unique_dir, file)
                new_path = os.path.join(self.unique_dir, clean_file)
                os.rename(old_path, new_path)
                log(f"Renamed file with problematic characters: {file} -> {clean_file}", "WARNING")
                file = clean_file
            
            file_path = os.path.join(self.unique_dir, file)
            converted_file_path = self.convert_file(file_path, "mp3")
            self.medias_list.append(converted_file_path)

        title_match = re.search(r'Found \d+ songs in (.*?) \(', output)
        if title_match:
            self.media_title = title_match.group(1)
            # Clean media title of any problematic characters
            self.media_title = ''.join(c if ord(c) < 0xD800 or ord(c) > 0xDFFF else '_' for c in self.media_title)
        else:
            log("Could not determine the album/playlist title from the output.", "ERROR")
            if self.medias_list:
                self.media_title = os.path.basename(self.unique_dir)
            else:
                log("No files found in the download directory.", "ERROR")

    def create_zip_for_album_or_playlist(self):
        # Clean media title of special characters and surrogate pairs
        media_title = ''.join(c if ord(c) < 0xD800 or ord(c) > 0xDFFF else '_' for c in self.media_title)
        media_title = re.sub(r'[|:*?"<>\\/]', '_', media_title)
        
        try:
            file_manager = FileManager(self.medias_list, self.output_path, media_title)
            file_manager.make_archive()
            self.final_file_name = file_manager.zip_final_filename
        except UnicodeEncodeError as e:
            log(f"Unicode error during zip creation: {e}", "ERROR")
            # Create a clean list with safe filenames
            clean_medias_list = []
            for file_path in self.medias_list:
                try:
                    # Test if the path can be properly encoded
                    file_path.encode('utf-8')
                    clean_medias_list.append(file_path)
                except UnicodeEncodeError:
                    # Create a clean copy with a safe name
                    dir_name = os.path.dirname(file_path)
                    base_name = os.path.basename(file_path)
                    clean_name = ''.join(c if ord(c) < 0xD800 or ord(c) > 0xDFFF else '_' for c in base_name)
                    new_path = os.path.join(dir_name, clean_name)
                    os.rename(file_path, new_path)
                    clean_medias_list.append(new_path)
                    log(f"Renamed file for zip: {base_name} -> {clean_name}", "WARNING")
            
            # Try again with clean list
            file_manager = FileManager(clean_medias_list, self.output_path, media_title)
            file_manager.make_archive()
            self.final_file_name = file_manager.zip_final_filename