#!/bin/sh
set -eu

tracker_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
python="$tracker_dir/../../.venv/bin/python"

if [ ! -x "$python" ]; then
    python3 -m venv "$tracker_dir/../../.venv"
fi
if ! "$python" -c 'import pandas, matplotlib, lxml, pypdf' >/dev/null 2>&1; then
    "$python" -m pip install -r "$tracker_dir/requirements.txt"
fi

exec "$python" "$tracker_dir/update_byd.py" "$@"
