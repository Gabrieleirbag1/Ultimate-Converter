FROM python:3.12.3-bullseye

RUN apt update -qq

RUN apt install ffmpeg -y

# deno: JavaScript runtime required by yt-dlp for YouTube downloads (on the PATH via pip)
RUN pip install spotdl==4.5.2 deno==2.9.8

ENTRYPOINT ["spotdl"]
