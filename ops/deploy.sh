#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p tmp
uv export --locked --no-default-groups --no-hashes --no-emit-project --format requirements-txt --no-header > tmp/requirements.txt
grep -v '^#' requirements.txt > tmp/required.txt
cmp tmp/requirements.txt tmp/required.txt
exec .venv/bin/python -m ops.cloud deploy
