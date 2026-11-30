FROM python:3.12-slim-bookworm

# The app starts other containers (spotdl, autotrace) and runs `docker exec inkscape`
# through the host Docker socket, giving them its own paths (src/uploads, src/output...).
# Those paths are resolved by the host daemon, so the app must live at the same path as
# on the host: server_ultimate_converter.sh passes it with --build-arg APP_DIR=<repo path>.
ARG APP_DIR=/home/dev/Ultimate-Converter

# HOME: the container runs as the host user (no home directory), yt-dlp and deno need
# a writable cache. PYTHONUNBUFFERED: logs reach `docker logs` right away.
ENV HOME=/tmp \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# ffmpeg for conversions, archive tools used by patool.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg p7zip-full cpio genisoimage xz-utils bzip2 zip unzip file \
    && rm -rf /var/lib/apt/lists/*

# Docker CLI only (the daemon is the host's, through the mounted socket).
COPY --from=docker:28-cli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR $APP_DIR
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip3 install -r requirements.txt
COPY . .

EXPOSE 8084
# One worker: the cleanup scheduler runs inside the app process (see src/wsgi.py).
# Threads serve the other users while a long download (Spotify playlist...) is running.
CMD ["python3", "-m", "gunicorn", "-w", "1", "--threads", "16", "-b", "0.0.0.0:8084", \
     "--timeout", "120", "--chdir", "src", "wsgi:app"]
