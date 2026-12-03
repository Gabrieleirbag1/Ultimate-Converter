# Ultimate-Converter

## Description

Ultimate-Converter is a powerful and versatile media conversion tool that allows users to effortlessly convert image, video, audio, vector and archive files between various formats. 
Additionally, you can download medias from few websites including Youtube, Spotify, SoundCloud, Twitter, Instagram, Tiktok and Reddit.

## Installation
To install Ultimate-Converter, you can use the following command:

```bash
./install.sh
```

## Run Inkscape container
```bash
./src/inkscape.sh
```

## Usage
To use Ultimate-Converter, you can run the following command:
```bash
python3 src/app.py
```
Access the web interface at `http://localhost:8085` (`PORT=xxxx` to change it; 8084 is used by the production container) and follow the instructions to convert your media files or download from supported websites.

## Deployment (Docker behind Apache)
The app runs in the `ultimate-converter` container (Gunicorn on `127.0.0.1:8084`), Apache only proxies to it:
a code change needs a container rebuild, not an Apache restart.
```bash
./install.sh                          # once: autotrace, inkscape and spotdl images
./src/inkscape.sh                     # once: inkscape container (restarts by itself)
./server_ultimate_converter.sh -b     # build the image and (re)start the container, after every change
./server_ultimate_converter.sh        # start | -it interactive | -s stop | -r restart
```
Logs: `logs/YYYY-MM-DD.log`. Database, uploads, output and secrets stay on the host (`src/`), mounted as volumes.
The container uses the host Docker socket to run spotdl, autotrace and inkscape.

Apache: copy `deploy/apache-ultimate-converter*.conf` to `/etc/apache2/sites-available/` (modules `proxy proxy_http headers`).
Start on boot with `sudo crontab -e`: `@reboot <path/to/this/repo>/server_ultimate_converter.sh`.

## Tests
```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -m "not network and not docker"   # offline suite, run by the CI on every pull request
pytest tests/live -m network             # real downloads (YouTube, TikTok, Twitter/X, Instagram, SoundCloud)
pytest tests/live -m "network or docker" # + Spotify / autotrace (needs ./install.sh images and src/secrets)
```
YouTube needs a JavaScript runtime: the `deno` package from `requirements.txt` provides it, no system install needed.
The offline suite needs `ffmpeg` and `7z` installed. The live tests use tiny public examples, which can disappear over time.

### Daily live check (self-hosted runner)
`.github/workflows/daily-live.yml` runs the live tests every day at 06:00 UTC and opens a `live-check` issue when they fail
(closed automatically once green again). It needs the `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` repository secrets.

It runs on a **self-hosted runner** with the `live-check` label: YouTube answers "Sign in to confirm you're not a bot"
to GitHub-hosted runner IPs, which also breaks Spotify (spotdl fetches the audio from YouTube).
The job builds and tests its own `spotdl-ci` / `autotrace-ci` images (`SPOTDL_IMAGE` / `AUTOTRACE_IMAGE`), so it never
replaces the `spotdl` / `autotrace` images used by the deployed app on the same Docker daemon.

0. **Security first (public repository):** in *Settings → Actions → General → Approval for running fork pull request
   workflows*, choose **Require approval for all external contributors**. Otherwise a pull request from a fork could
   target the runner and run code on the machine, with access to Docker (hence to the whole host).
1. Download the runner: *Settings → Actions → Runners → New self-hosted runner → Linux / x64*, copy the *Download* commands:
   ```bash
   mkdir ~/actions-runner && cd ~/actions-runner
   # curl -o actions-runner-linux-x64-<version>.tar.gz -L https://github.com/actions/runner/releases/download/...
   # tar xzf ./actions-runner-linux-x64-<version>.tar.gz
   ```
2. Register it with the `live-check` label (the registration token is valid for 1 hour):
   ```bash
   cd ~/actions-runner
   ./config.sh --unattended \
     --url https://github.com/Gabrieleirbag1/Ultimate-Converter \
     --token "$(gh api -X POST repos/Gabrieleirbag1/Ultimate-Converter/actions/runners/registration-token --jq .token)" \
     --name "$(hostname)-live" --labels live-check
   ```
3. Install it as a service, so it restarts with the machine (replace `dev` with the user running it, who needs
   access to `docker`, `gh`, `ffmpeg` and `7z`):
   ```bash
   sudo ./svc.sh install dev
   sudo ./svc.sh start
   sudo ./svc.sh status
   ```
   The runner must then show as **Idle** in *Settings → Actions → Runners*.
   Run the check by hand with `gh workflow run daily-live.yml`.

## Debug helper for spotdl container
bash `docker run --rm -v "$(pwd)/spotdl-errors:/root/.spotdl/errors" spotdl https://open.spotify.com/intl-fr/track/4aKkhZmKHRqW1mYKI0VTtC?si=6c64207e0ed14ba2`
bash `cat $(ls -t spotdl-errors/ffmpeg_error_*.txt | head -1)`

## Secrets

### Instagram
The session is optional: without a valid one, public reels, photos and carousels are downloaded anonymously with yt-dlp.
Instagram often invalidates sessions created from a server IP; when it does, the app falls back to yt-dlp automatically.

To use an account (needed for private posts), save its session directly where the app reads it:
```bash
instaloader --login <instagram_username> --sessionfile=<path/to/this/repo>/src/secrets/instaloader-session
# or reuse a browser where you are logged in to Instagram
instaloader --load-cookies <browser> --sessionfile=<path/to/this/repo>/src/secrets/instaloader-session

sudo chown <user>:<group> src/secrets/instaloader-session # for apache deployment with mod_wsgi
```

### Spotify
To get the Spotify client ID and client secret, you need to create a Spotify Developer account and register an application. Follow these steps:
1. Go to the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard/applications)
2. Log in with your Spotify account or create a new one if you don't have an account
3. Click on "Create an App" and fill in the required information (App name, description, etc.)
4. Once the app is created, you will be redirected to the app's dashboard. Here, you can find the "Client ID" and "Client Secret" under the "Settings" tab. Copy these values and save them in a secure location.
5. Find the file src/secrets/spotify.secrets and add the following lines, replacing <client_id> and <client_secret> with the values you copied from the Spotify Developer Dashboard:
```
CLIENT_ID=<client_id>
CLIENT_SECRET=<client_secret>
```

### Reddit
Hosted videos (`v.redd.it` links), pictures (`i.redd.it`, `preview.redd.it`) and GIFs download without any setup.
Post, comment, gallery and share links (`reddit.com/r/<sub>/comments/...`, `/s/...`, `redd.it/<id>`) are read through the Reddit API,
which Reddit blocks for anonymous requests coming from most servers ("You've been blocked by network security").
Without any setup the public JSON API is tried, which still works from most home connections. Otherwise, use one of:

**Cookies of a Reddit account** (Reddit no longer lets everyone create API apps):
1. Log in to Reddit in your browser
2. Export only the cookies of reddit.com in the Netscape `cookies.txt` format, with an extension such as
   "Get cookies.txt LOCALLY" (Chrome/Firefox)
3. Save the file as src/secrets/reddit-cookies.txt (it is read on every download: no restart needed to refresh it)

The file must contain the `reddit_session` cookie. It gives access to the account: use a dedicated account and keep the file private.

**OAuth API app** (if you have an existing app on [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps) or access was granted by Reddit):
fill src/secrets/reddit.secret with the client ID (string under the app name) and the secret. It has priority over the cookies.
```
CLIENT_ID=<client_id>
CLIENT_SECRET=<client_secret>
```

# Acknowledgments
- [Inkscape](https://inkscape.org/) - A powerful vector graphics editor used for converting vector files.
- [AutoTrace](https://github.com/autotrace/autotrace) - A tool for converting bitmap images to vector graphics.
- [SpotDL](https://github.com/spotdl/spotdl) - A command-line tool for downloading music from Spotify.
- [FFmpeg](https://ffmpeg.org/) - A multimedia framework used for converting audio and video files.
- [Youtube-DL](https://github.com/ytdl-org/youtube-dl) - A command-line program for downloading videos from YouTube and other websites.

# Author
- [@Missclick](https://www.github.com/Gabrieleirbag1) (Developer)  
  E-mail : gabrielgarronedev@gmail.com  
  Discord : missclick.net

# License
This project is licensed under the custom Ultimate-Converter Non-Commercial License - see the [LICENSE](LICENSE) file for details.
PLEASE do not sell or redistribute this software without permission from the author. For inquiries, please contact the author directly.