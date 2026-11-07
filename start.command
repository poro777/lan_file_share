#!/bin/bash
set -eu
cd "$(dirname "$0")"

finish() {
  result=$?
  if [ "$result" -ne 0 ] && [ "$result" -ne 130 ]; then
    printf '\n啟動失敗，請查看上方訊息。按 Enter 關閉。\n'
    read -r _reply || true
  fi
}
trap finish EXIT

# Use a separate environment so copying this folder from Windows works too.
python_bin=""
for candidate in /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && \
     "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' 2>/dev/null; then
    python_bin="$candidate"
    break
  fi
done
if [ -z "$python_bin" ]; then
  printf '需要 Python 3.10 以上版本。請從 https://www.python.org/downloads/macos/ 安裝後重試。\n'
  exit 1
fi

if [ ! -x .venv-mac/bin/python ]; then
  "$python_bin" -m venv .venv-mac
fi
if ! .venv-mac/bin/python -c 'import importlib.metadata; assert importlib.metadata.version("qrcode") == "8.2"' >/dev/null 2>&1; then
  .venv-mac/bin/python -m pip install -r requirements.txt
fi
.venv-mac/bin/python app.py "$@"
