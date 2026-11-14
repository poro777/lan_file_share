#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"

# Keep Linux dependencies separate from Windows and macOS environments.
python_bin=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 && \
     "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' 2>/dev/null; then
    python_bin="$candidate"
    break
  fi
done
if [ -z "$python_bin" ]; then
  printf '需要 Python 3.10 以上版本，請安裝後重試。\n' >&2
  exit 1
fi

if [ ! -x .venv-linux/bin/python ] || \
   ! .venv-linux/bin/python -m pip --version >/dev/null 2>&1; then
  if ! "$python_bin" -m venv .venv-linux; then
    printf '無法建立虛擬環境。請確認已安裝 Python venv 支援（Ubuntu / Debian 通常為 python3-venv）。\n' >&2
    exit 1
  fi
fi
if ! .venv-linux/bin/python -c 'import importlib.metadata; assert importlib.metadata.version("qrcode") == "8.2"' >/dev/null 2>&1; then
  .venv-linux/bin/python -m pip install -r requirements.txt
fi
exec .venv-linux/bin/python app.py "$@"
