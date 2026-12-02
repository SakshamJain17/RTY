#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
exec uv run uvicorn backend.app:app --host 127.0.0.1 --port 8770
