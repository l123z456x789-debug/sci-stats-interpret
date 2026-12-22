#!/usr/bin/env sh
# run_pipeline.sh -- thin wrapper delegating to run_all.py
# Kept for compatibility with the README/SUBMISSION references.
set -u
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SKILL_DIR=$(dirname "$HERE")
PY=${PYTHON:-python3}
if ! command -v "$PY" >/dev/null 2>&1; then
    PY=python
fi
exec "$PY" "$HERE/run_all.py" "$@"
