#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
exec python3 -Bu scripts/python/linux_host.py serve --port 25551 "$@"
