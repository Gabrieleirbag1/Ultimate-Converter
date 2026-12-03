FROM python:3.12-trixie

# Debian 11 (bullseye) is end-of-life: its security mirror no longer serves
# packages, so stay on a supported Debian release (13, trixie).
# update + install in one layer so a cached `apt-get update` never goes stale.
RUN apt-get update -qq \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

# deno: JavaScript runtime required by yt-dlp for YouTube downloads (on the PATH via pip)
RUN pip install --no-cache-dir spotdl==4.5.2 deno==2.9.8

ENTRYPOINT ["spotdl"]
