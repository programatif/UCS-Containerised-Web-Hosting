#!/bin/sh
# Keep this Terminal open while using the controller API.
set -eu
cd "$(dirname "$0")"
if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    echo "Open Docker Desktop or start Docker Engine, then run this script again."
    exit 1
fi
if [ ! -x .venv/bin/python ]; then
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Install Python 3.11 or later.")'
    python3 -m venv .venv
fi
if ! cmp -s requirements.txt .venv/installed-requirements.txt; then
    .venv/bin/python -m pip install -r requirements.txt
    cp requirements.txt .venv/installed-requirements.txt
fi
.venv/bin/python manage.py init
.venv/bin/python manage.py prepare
exec .venv/bin/python manage.py serve
