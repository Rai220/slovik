#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if /usr/bin/curl -fsS --max-time 2 http://127.0.0.1:8896/ 2>/dev/null | /usr/bin/grep -q 'Словик · Стенд'; then
  /usr/bin/open http://127.0.0.1:8896/
  exit 0
fi
if [[ ! -x .venv/bin/python ]]; then uv sync --locked --group deploy; fi
if [[ ! -d web/node_modules ]]; then (cd web && npm ci); fi
exec .venv/bin/python -m ops.demo --open
