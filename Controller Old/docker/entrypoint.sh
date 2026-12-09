#!/bin/sh
set -eu
umask 077

case "$UCS_DOCKER_DATA_DIR" in
    /) echo "Choose a dedicated absolute UCS_DOCKER_DATA_DIR, not /." >&2; exit 1 ;;
    /*) ;;
    *) echo "UCS_DOCKER_DATA_DIR must be an absolute host directory." >&2; exit 1 ;;
esac

app_dir="$UCS_DOCKER_DATA_DIR/app"
export UCS_STATE_DIR="$UCS_DOCKER_DATA_DIR/state"
mkdir -p "$app_dir"
# Preserve readable template permissions for the unprivileged website servers.
# Source, server configs, routes and student files now exist at host-visible paths.
cp -a /opt/ucs-controller/. "$app_dir/"
cd "$app_dir"

if [ "${1:-serve}" = serve ]; then
    if ! docker info >/dev/null 2>&1; then
        echo "Cannot access the VM's Docker Engine. Check /var/run/docker.sock and Docker service status." >&2
        exit 1
    fi
    python manage.py init
    python manage.py prepare
    exec python manage.py serve
fi

exec "$@"
