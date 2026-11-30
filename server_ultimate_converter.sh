#!/bin/bash

# Manages the "ultimate-converter" Docker container (Apache proxies ultimate-converter.missclick.net to it).
#
# Usage:
#   ./server_ultimate_converter.sh [option]
#
# Options:
#   (no option)       Start the container in detached mode.
#   -it               Start the container in interactive mode.
#   -s                Stop the container.
#   -r                Restart the container.
#   -b                Rebuild the image, then restart the container (after a code change).
#
# Port 8084 is only published on 127.0.0.1: the app trusts Apache as its single proxy hop.
# Volumes (kept on the host, so they survive the --rm containers):
#   - $HOST_SRC_DIR/instance -> SQLite database
#   - $HOST_SRC_DIR/uploads  -> uploaded files
#   - $HOST_SRC_DIR/output   -> converted / downloaded files
#   - $HOST_SRC_DIR/secrets  -> Instagram / Spotify secrets (read-only, excluded from the image)
#   - /var/run/docker.sock   -> the app runs the spotdl and autotrace containers and `docker exec inkscape`
#                               (start the inkscape container once with ./src/inkscape.sh)
# The app lives at the same path in the container as on the host (build argument APP_DIR),
# because it passes its own paths to the containers it starts, and the host daemon resolves them.
# The container runs as the owner of src/ (not root), so the files it writes stay editable on the host.
#
# Logs: everything the container prints is appended to one file per day, $LOG_DIR/YYYY-MM-DD.log
# (logs/ next to this script, git-ignored), each line prefixed with its time, until the container stops.

CONTAINER_NAME="ultimate-converter"
IMAGE="ultimate-converter:latest"
PORT=8084

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Same path inside the container as on the host (see above).
APP_DIR="$SCRIPT_DIR"
HOST_SRC_DIR="$SCRIPT_DIR/src"
LOG_DIR="${LOG_DIR:-$SCRIPT_DIR/logs}"
DOCKER_SOCKET="/var/run/docker.sock"

# Run docker directly when the user can (root, docker group), with sudo otherwise.
if [ "$(id -u)" -eq 0 ] || [ -w "$DOCKER_SOCKET" ]; then
    DOCKER=(docker)
else
    DOCKER=(sudo docker)
fi

# Created here, not by Docker: Docker would create missing folders owned by root.
mkdir -p "$HOST_SRC_DIR/instance" "$HOST_SRC_DIR/uploads" "$HOST_SRC_DIR/output" "$HOST_SRC_DIR/secrets" "$LOG_DIR"

RUN_OPTIONS=(
    --name "$CONTAINER_NAME"
    -p "127.0.0.1:$PORT:$PORT"
    # Owner of src/, even when this script runs as root (crontab @reboot).
    --user "$(stat -c %u:%g "$HOST_SRC_DIR")"
    --group-add "$(stat -c %g "$DOCKER_SOCKET")"
    -v "$DOCKER_SOCKET:$DOCKER_SOCKET"
    -v "$HOST_SRC_DIR/instance:$APP_DIR/src/instance"
    -v "$HOST_SRC_DIR/uploads:$APP_DIR/src/uploads"
    -v "$HOST_SRC_DIR/output:$APP_DIR/src/output"
    -v "$HOST_SRC_DIR/secrets:$APP_DIR/src/secrets:ro"
    # Same time zone as the host for the logs and the download links expiry.
    -v /etc/localtime:/etc/localtime:ro
)

# Reads log lines on stdin and appends each one to the file of the current day ($LOG_DIR/YYYY-MM-DD.log),
# so a new file starts at midnight without restarting anything. --tee also prints the lines on the terminal.
write_daily_logs() {
    local line now
    while IFS= read -r line || [ -n "$line" ]; do
        printf -v now '%(%F %T)T' -1    # bash builtin: no `date` process per line
        printf '%s %s\n' "${now#* }" "$line" >> "$LOG_DIR/${now%% *}.log"
        [ "$1" = "--tee" ] && printf '%s\n' "$line"
    done
}

# At boot (crontab @reboot), the Docker daemon may not be ready yet.
wait_for_docker() {
    local i
    for i in $(seq 1 30); do
        "${DOCKER[@]}" info >/dev/null 2>&1 && return 0
        sleep 2
    done
    echo "Docker is not available" >&2
    return 1
}

build_image() {
    "${DOCKER[@]}" build --build-arg APP_DIR="$APP_DIR" -t "$IMAGE" "$SCRIPT_DIR"
}

start_detached() {
    wait_for_docker || return
    "${DOCKER[@]}" run -d --rm "${RUN_OPTIONS[@]}" "$IMAGE" || return
    # Copies the container's output into the daily log files in the background; stops by itself with the container.
    # sudo -n: never waits for a password in the background (the run above just asked for it).
    # trap '' HUP: keeps running after the terminal is closed.
    local logs_command=("${DOCKER[@]}")
    [ "${DOCKER[0]}" = "sudo" ] && logs_command=(sudo -n docker)
    (trap '' HUP; "${logs_command[@]}" logs -f "$CONTAINER_NAME" 2>&1 | write_daily_logs) </dev/null >/dev/null 2>&1 &
    echo "Logs: $LOG_DIR/$(date +%F).log"
}

start_interactive() {
    "${DOCKER[@]}" run -it --rm "${RUN_OPTIONS[@]}" "$IMAGE" 2>&1 | write_daily_logs --tee
}

stop_container() {
    "${DOCKER[@]}" stop "$CONTAINER_NAME"
}

restart_container() {
    # Ignore the error when the container is not running.
    stop_container 2>/dev/null
    start_detached
}

case "$1" in
    -it)
        start_interactive
        ;;
    -s)
        stop_container
        ;;
    -r)
        restart_container
        ;;
    -b)
        build_image && restart_container
        ;;
    *)
        start_detached
        ;;
esac
