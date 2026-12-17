#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x .venv311/bin/python || ! -f manager/dist/index.html ]]; then
    echo "Run bash setup-manager.sh first." >&2
    exit 1
fi
export CLEARCOTE_MANAGER_DATA="${CLEARCOTE_MANAGER_DATA:-$PWD/.runtime/manager}"
export R0_BROWSER_KERNELS_DIR="${R0_BROWSER_KERNELS_DIR:-$PWD/.runtime/kernels}"
port="${R0_MANAGER_PORT:-19740}"
args=(--port "$port")
if [[ "${1:-}" != "--no-open" ]]; then args+=(--desktop); fi
echo "Manager http://127.0.0.1:$port/ (Ctrl+C to stop)"
exec .venv311/bin/python -X utf8 manager/server.py "${args[@]}"
