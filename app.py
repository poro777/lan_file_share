"""Local file management, LAN downloads, and a shared text conversation."""
from __future__ import annotations

import argparse
import html
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit
import webbrowser
import zipfile

import qrcode
from qrcode.image.svg import SvgPathFillImage

ROOT = Path(__file__).resolve().parent
TEXT_LIMIT = 20000
TEXT_HISTORY_LIMIT = 200
STATIC_FILES = {
    "style.css": "text/css; charset=utf-8",
    "common.js": "text/javascript; charset=utf-8",
    "host.js": "text/javascript; charset=utf-8",
    "client.js": "text/javascript; charset=utf-8",
    "text.js": "text/javascript; charset=utf-8",
}


def lan_addresses():
    """Read interface IPv4 addresses, preferring the default network interface."""
    found = []
    if sys.platform == "win32":
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "Get-NetIPConfiguration | Sort-Object @{Expression={if ($_.IPv4DefaultGateway) {0} else {1}}} | ForEach-Object { $_.IPv4Address.IPAddress }"],
                capture_output=True, text=True, timeout=12,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            found.extend(result.stdout.splitlines())
        except (OSError, subprocess.TimeoutExpired):
            pass
    elif sys.platform == "darwin":
        try:
            route = subprocess.run(
                ["/sbin/route", "-n", "get", "default"],
                capture_output=True, text=True, timeout=5,
            )
            interface = re.search(r"^\s*interface:\s*(\S+)", route.stdout, re.MULTILINE)
            if interface:
                result = subprocess.run(
                    ["/usr/sbin/ipconfig", "getifaddr", interface.group(1)],
                    capture_output=True, text=True, timeout=5,
                )
                found.extend(result.stdout.splitlines())
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            result = subprocess.run(
                ["/sbin/ifconfig"], capture_output=True, text=True, timeout=5,
            )
            found.extend(re.findall(r"\binet\s+(\d+\.\d+\.\d+\.\d+)", result.stdout))
        except (OSError, subprocess.TimeoutExpired):
            pass
    elif sys.platform.startswith("linux"):
        default_interfaces = []
        try:
            result = subprocess.run(
                ["ip", "-4", "route", "show", "default"],
                capture_output=True, text=True, timeout=5,
            )
            default_interfaces = re.findall(r"\bdev\s+(\S+)", result.stdout)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            result = subprocess.run(
                ["ip", "-o", "-4", "addr", "show", "up", "scope", "global"],
                capture_output=True, text=True, timeout=5,
            )
            interfaces = re.findall(
                r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/",
                result.stdout, re.MULTILINE,
            )
            interfaces.sort(key=lambda item: item[0].split("@", 1)[0] not in default_interfaces)
            found.extend(address for _, address in interfaces)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if not found:
            try:
                result = subprocess.run(
                    ["hostname", "-I"], capture_output=True, text=True, timeout=5,
                )
                found.extend(result.stdout.split())
            except (OSError, subprocess.TimeoutExpired):
                pass
    try:
        found.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    addresses = []
    for raw in found:
        try:
            addr = ipaddress.ip_address(raw.strip())
        except ValueError:
            continue
        if addr.version == 4 and not (addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast):
            if str(addr) not in addresses:
                addresses.append(str(addr))
    return addresses


def public_item(item):
    return {key: item[key] for key in ("token", "name", "size", "created_at", "expires_at", "kind")}


def host_item(item):
    """Host view of a share: also reveals where the file lives on this computer."""
    return {**public_item(item), "location": item["location"]}


def reveal_in_file_manager(path):
    """Open the system file manager at a shared item (host-only action)."""
    path = Path(path)
    if sys.platform == "win32":
        # Windows paths cannot contain quotes, so this command line is unambiguous.
        subprocess.Popen(f'explorer /select,"{path}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def local_path(raw):
    """Accept Finder's Copy as Pathname, quoted paths, ~, and local file URLs."""
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 8192:
        raise ValueError("請貼上這台電腦上的完整檔案或資料夾路徑。")
    value = raw.strip()
    if value[0:1] in ("'", '"') and value[-1:] == value[0:1]:
        value = value[1:-1]
    if value.startswith("file://"):
        url = urlsplit(value)
        if url.netloc not in ("", "localhost") or url.query or url.fragment:
            raise ValueError("只接受這台電腦上的本機檔案網址。")
        value = unquote(url.path)
        if os.name == "nt" and re.match(r"^/[A-Za-z]:/", value):
            value = value[1:]
    if any(ord(char) < 32 for char in value):
        raise ValueError("路徑含有無法使用的字元。")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError("請使用完整路徑，例如 /Users/你的名字/Downloads/檔案.pdf。")
    return path.resolve(strict=True)


def create_folder_zip(folder, destination):
    """Take a ZIP snapshot; never follow nested symlinks or package special files."""
    def walk_error(error):
        raise error

    # Materialize the manifest before opening the ZIP, so it cannot include itself.
    entries = []
    total_size = 0
    resolved_destination = destination.resolve()
    for current, directories, files in os.walk(folder, followlinks=False, onerror=walk_error):
        current = Path(current)
        directories[:] = [name for name in directories if not (current / name).is_symlink()]
        entries.append((current, True))
        for name in files:
            source = current / name
            info = source.lstat()
            if not stat.S_ISREG(info.st_mode):
                continue
            if source.resolve() == resolved_destination:
                continue
            total_size += info.st_size
            entries.append((source, False))
    if total_size * 1.02 + len(entries) * 1024 + 64 * 1024 * 1024 > shutil.disk_usage(destination.parent).free:
        raise ValueError("暫存空間不足，無法建立這個資料夾的 ZIP。")
    root_name = folder.name or "shared-folder"
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1, strict_timestamps=False) as archive:
        for source, is_directory in entries:
            # Refuse changes into symbolic links while the snapshot is being made.
            if source.is_symlink() or not source.resolve().is_relative_to(folder):
                raise ValueError("資料夾內容在打包時變更，請重新分享。")
            relative = source.relative_to(folder).as_posix()
            name = root_name if relative == "." else root_name + "/" + relative
            if is_directory:
                archive.writestr(name + "/", b"")
            else:
                if not stat.S_ISREG(source.stat().st_mode):
                    raise ValueError("資料夾內容在打包時變更，請重新分享。")
                archive.write(source, name)


class ShareServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, storage, addresses=None, upload_storage=None):
        self.storage = Path(storage)
        self.upload_storage = Path(upload_storage if upload_storage is not None else ROOT / "uploads").expanduser().resolve()
        self.addresses = lan_addresses() if addresses is None else addresses
        self.admin_token = secrets.token_urlsafe(32)
        # LAN pages (download space + text) share one per-run token; it never grants management.
        self.client_token = secrets.token_urlsafe(32)
        self.messages = []
        self.message_sequence = 0
        self.text_session = secrets.token_hex(16)
        self.files = {}
        self.lock = threading.RLock()
        super().__init__(address, Handler)

    def expire(self):
        with self.lock:
            for token, item in list(self.files.items()):
                expired = item["expires_at"] and item["expires_at"] <= time.time()
                changed = False
                try:
                    info = item["path"].stat()
                    changed = not stat.S_ISREG(info.st_mode) or (
                        not item["owned"] and fingerprint(info) != item["fingerprint"])
                except OSError:
                    changed = True
                if expired or changed:
                    self.remove(token)

    def register(self, path, name, hours, *, owned, kind, token=None, location=None):
        info = path.stat()
        now = time.time()
        item = {"token": token or secrets.token_urlsafe(24), "name": name,
                "size": info.st_size, "created_at": now,
                "expires_at": now + hours * 3600 if hours else None,
                "path": path, "owned": owned, "kind": kind,
                "location": str(location or path),
                "fingerprint": fingerprint(info)}
        with self.lock:
            self.files[item["token"]] = item
        return item

    def remove(self, token):
        with self.lock:
            item = self.files.pop(token, None)
            if item and item["owned"]:
                try:
                    item["path"].unlink(missing_ok=True)
                except OSError:
                    # On Windows an active download may still own the file handle.
                    pass
            return item is not None


class Handler(BaseHTTPRequestHandler):
    server_version = "LANShare/1.0"
    timeout = 300

    def log_message(self, fmt, *args):
        # Download URLs are secrets; avoid writing tokens to console logs.
        pass

    def reply(self, status, data, content_type="application/json; charset=utf-8", headers=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def error(self, status, message):
        self.reply(status, {"error": message})

    def local(self):
        try:
            host = urlsplit("http://" + self.headers.get("Host", "")).hostname
            return ipaddress.ip_address(self.client_address[0]).is_loopback and host in ("localhost", "127.0.0.1", "::1")
        except ValueError:
            return False

    def authorized(self):
        if not self.local() or not secrets.compare_digest(self.headers.get("X-Admin-Token", ""), self.server.admin_token):
            self.error(403, "請在分享主機的 localhost 網頁管理分享。")
            return False
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.headers.get("Host", ""):
            self.error(403, "不允許其他網站操作分享。")
            return False
        return True

    def client_allowed(self):
        """LAN writes need the per-run client token and, when sent, a same-host Origin."""
        origin = self.headers.get("Origin")
        if (not secrets.compare_digest(self.headers.get("X-Client-Token", ""), self.server.client_token)
                or (origin and origin != "http://" + self.headers.get("Host", ""))):
            self.error(403, "請重新整理這台主機提供的頁面，再試一次。")
            return False
        return True

    def get_file(self, token):
        self.server.expire()
        with self.server.lock:
            return self.server.files.get(token)

    def lan_address(self, query):
        address = query.get("host", [""])[0]
        return address if address in self.server.addresses else None

    def page(self, name, **values):
        page = (ROOT / "static" / name).read_text(encoding="utf-8")
        panel = (ROOT / "static" / "text-panel.html").read_text(encoding="utf-8")
        page = page.replace("__TEXT_PANEL__", panel)
        for key, value in values.items():
            page = page.replace(f"__{key}__", value)
        return self.reply(200, page.encode("utf-8"), "text/html; charset=utf-8")

    def redirect(self, location):
        return self.reply(302, b"", headers={"Location": location})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        parts = url.path.strip("/").split("/")
        # Pages
        if url.path == "/":
            if not self.local():
                return self.redirect("/space")
            return self.page("host.html", ADMIN_TOKEN=self.server.admin_token, CLIENT_TOKEN=self.server.client_token)
        if url.path == "/space":
            return self.page("client.html", CLIENT_TOKEN=self.server.client_token)
        if url.path in ("/downloads", "/uploads"):
            return self.redirect("/space")
        if url.path == "/text":
            return self.redirect("/space#text")
        if len(parts) == 2 and parts[0] == "static" and parts[1] in STATIC_FILES:
            return self.reply(200, (ROOT / "static" / parts[1]).read_bytes(), STATIC_FILES[parts[1]])
        if len(parts) == 2 and parts[0] in ("s", "download"):
            item = self.get_file(parts[1])
            if not item:
                return self.reply(404, self.download_page(None).encode("utf-8"), "text/html; charset=utf-8")
            if parts[0] == "s":
                return self.reply(200, self.download_page(item).encode("utf-8"), "text/html; charset=utf-8")
            return self.download(item)
        # Client API
        if url.path == "/api/files":
            self.server.expire()
            with self.server.lock:
                files = [public_item(item) for item in self.server.files.values()]
            return self.reply(200, {"files": files})
        if url.path == "/api/text":
            return self.text_history(query)
        # Host API
        if url.path == "/api/host/state":
            if not self.authorized():
                return
            self.server.expire()
            with self.server.lock:
                files = [host_item(item) for item in self.server.files.values()]
            return self.reply(200, {"files": files, "addresses": self.server.addresses,
                                    "port": self.server.server_port,
                                    "upload_directory": str(self.server.upload_storage)})
        if url.path == "/api/host/qr":
            if not self.authorized():
                return
            address = self.lan_address(query)
            if not address:
                return self.error(400, "請選擇有效的區網 IP。")
            token = query.get("token", [""])[0]
            if token:
                if not self.get_file(token):
                    return self.error(404, "分享已結束。")
                link, filename = f"http://{address}:{self.server.server_port}/s/{token}", "share-qr.svg"
            else:
                link, filename = f"http://{address}:{self.server.server_port}/space", "lan-drop-qr.svg"
            qr = qrcode.make(link, image_factory=SvgPathFillImage, border=4)
            return self.reply(200, qr.to_string(), "image/svg+xml",
                              {"Content-Disposition": f'attachment; filename="{filename}"'})
        return self.error(404, "找不到此頁面。")

    def text_history(self, query):
        try:
            after = int(query.get("after", ["0"])[0])
            if after < 0:
                raise ValueError
        except ValueError:
            return self.error(400, "對話更新位置不正確。")
        with self.server.lock:
            if query.get("session", [""])[0] != self.server.text_session or after > self.server.message_sequence:
                after = 0
            data = {"messages": [item for item in self.server.messages if item["id"] > after],
                    "session": self.server.text_session,
                    "latest_id": self.server.message_sequence,
                    "oldest_id": self.server.messages[0]["id"] if self.server.messages else 0}
        return self.reply(200, data)

    def download_page(self, item):
        if item:
            title = html.escape(item["name"])
            size = f'{item["size"] / 1024 / 1024:.2f} MB' if item["size"] >= 1024 * 1024 else f'{item["size"]:,} bytes'
            content = f'<div class="download-icon">↓</div><p class="eyebrow">來自同一區網的分享</p><h1>{title}</h1><p class="muted">{size} · 檔案由對方的電腦提供</p><a class="button primary download-button" href="/download/{item["token"]}">下載檔案 <span>↓</span></a><p class="hint">下載期間，請保持分享電腦開啟。</p>'
        else:
            content = '<div class="download-icon">×</div><h1>分享已結束</h1><p class="muted">檔案已移除或變更、連結已到期，或分享程式已重新啟動。</p><p class="hint">請向分享者取得新的 QR Code。</p>'
        content += '<nav class="download-links"><a class="text-button" href="/space">查看所有檔案 →</a><a class="text-button" href="/space#text">文字快傳 →</a></nav>'
        return f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>區網快傳 · 下載</title><link rel="stylesheet" href="/static/style.css"></head><body class="download-body"><main class="download-card">{content}</main></body></html>'

    def download(self, item):
        try:
            source = item["path"].open("rb")
        except OSError:
            return self.error(404, "分享已結束。")
        with source:
            if not item["owned"] and fingerprint(os.fstat(source.fileno())) != item["fingerprint"]:
                self.server.remove(item["token"])
                return self.error(410, "原始檔案已變更，請向分享者取得新連結。")
            size = item["size"]
            start, end, partial = 0, size - 1, False
            value = self.headers.get("Range")
            if value:
                try:
                    if not value.startswith("bytes=") or "," in value or size == 0:
                        raise ValueError
                    first, last = value[6:].split("-", 1)
                    if first:
                        start = int(first)
                        end = min(int(last), size - 1) if last else size - 1
                    else:
                        suffix = int(last)
                        if suffix <= 0:
                            raise ValueError
                        start = max(0, size - suffix)
                    if start < 0 or start >= size or end < start:
                        raise ValueError
                    partial = True
                except ValueError:
                    return self.reply(416, b"", headers={"Content-Range": f"bytes */{size}"})
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", "attachment; filename=\"download\"; filename*=UTF-8''" + quote(item["name"], safe=""))
            self.send_header("Content-Length", str(max(0, end - start + 1)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            source.seek(start)
            remaining = end - start + 1
            try:
                while remaining > 0:
                    block = source.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass

    def do_POST(self):
        path = urlsplit(self.path).path
        parts = path.strip("/").split("/")
        if path in ("/api/text", "/api/files"):
            if not self.client_allowed():
                return
            return self.receive_text() if path == "/api/text" else self.receive_upload(persistent=True)
        if not self.authorized():
            return
        if path == "/api/host/files":
            return self.receive_upload(persistent=False)
        if path == "/api/host/path":
            return self.share_path()
        if len(parts) == 5 and parts[:3] == ["api", "host", "files"] and parts[4] == "reveal":
            return self.reveal(parts[3])
        return self.error(404, "找不到此操作。")

    def reveal(self, token):
        item = self.get_file(token)
        if not item:
            return self.error(404, "分享已結束。")
        try:
            reveal_in_file_manager(item["location"])
        except OSError:
            return self.error(500, "無法開啟檔案位置，請複製路徑後手動前往。")
        return self.reply(200, {"revealed": True})

    def receive_text(self):
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 < length <= 128 * 1024 or self.headers.get("Transfer-Encoding"):
                raise ValueError
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
            text = data.get("text")
            sender = data.get("sender", "訪客")
            if (not isinstance(text, str) or not text.strip() or len(text) > TEXT_LIMIT
                    or not isinstance(sender, str) or len(sender) > 40
                    or any(ord(char) < 32 for char in sender)):
                raise ValueError
            # Reject lone surrogates before they can enter the shared history.
            text.encode("utf-8")
            sender.encode("utf-8")
        except (ValueError, UnicodeError):
            return self.error(400, "請傳送 1 至 20,000 字的文字，顯示名稱最多 40 字。")
        with self.server.lock:
            self.server.message_sequence += 1
            item = {"id": self.server.message_sequence, "text": text,
                    "sender": sender.strip() or "訪客", "created_at": time.time()}
            self.server.messages.append(item)
            del self.server.messages[:-TEXT_HISTORY_LIMIT]
        return self.reply(201, item)

    def receive_upload(self, *, persistent):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        try:
            name = query.get("name", [""])[0].replace("\\", "/").rsplit("/", 1)[-1]
            if not name or len(name) > 255 or any(ord(char) < 32 for char in name):
                raise ValueError
            length = int(self.headers.get("Content-Length", "-1"))
            hours = 0 if persistent else int(query.get("hours", ["24"])[0])
            if length < 0 or hours not in (0, 1, 24):
                raise ValueError
            if self.headers.get("Transfer-Encoding"):
                raise ValueError
        except ValueError:
            return self.error(400, "檔名、檔案大小或有效時間不正確。")
        token = secrets.token_urlsafe(24)
        directory = None
        path = None
        registered = False
        failed = False
        try:
            storage = self.server.upload_storage if persistent else self.server.storage
            storage.mkdir(parents=True, exist_ok=True)
            if length + 64 * 1024 * 1024 > shutil.disk_usage(storage).free:
                return self.error(413, "電腦儲存空間不足，請選擇較小的檔案。")
            if persistent:
                # Keep a readable, portable filename; unique directories prevent overwrites.
                saved_name = re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .") or "file"
                if saved_name.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}:
                    saved_name = "_" + saved_name
                while len(saved_name.encode("utf-8")) > 200:
                    saved_name = saved_name[:-1]
                saved_name = saved_name.rstrip(" .")
                directory = storage / token
                directory.mkdir()
                path = directory / ".upload-part"
            else:
                path = storage / token
            with path.open("xb") as target:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ConnectionError("上傳中斷")
                    target.write(chunk)
                    remaining -= len(chunk)
            if persistent:
                destination = directory / saved_name
                path.rename(destination)
                path = destination
            item = self.server.register(path, name, hours, owned=not persistent,
                                        kind="saved" if persistent else "upload", token=token)
            registered = True
        except (OSError, ConnectionError):
            failed = True
        finally:
            if not registered and path is not None:
                path.unlink(missing_ok=True)
                if directory is not None:
                    directory.rmdir()
        # A disconnected client after commit must not delete a completed upload.
        try:
            if failed:
                return self.error(400, "上傳失敗或已取消，請重試。")
            return self.reply(201, public_item(item))
        except OSError:
            pass

    def share_path(self):
        archive_path = None
        archive_registered = False
        error_response = None
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 < length <= 16384 or self.headers.get("Transfer-Encoding"):
                raise ValueError("路徑資料不正確或過長。")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("路徑資料不正確。")
            hours = data.get("hours", 24)
            if type(hours) is not int or hours not in (0, 1, 24):
                raise ValueError("有效時間不正確。")
            source = local_path(data.get("path"))
            if source.is_file():
                # Verify readability now, instead of publishing a broken download.
                with source.open("rb"):
                    pass
                item = self.server.register(source, source.name, hours, owned=False, kind="direct")
            elif source.is_dir():
                if source == self.server.storage or self.server.storage.is_relative_to(source):
                    raise ValueError("此資料夾包含程式的暫存區，請選擇其中要分享的子資料夾。")
                archive_path = self.server.storage / secrets.token_urlsafe(24)
                create_folder_zip(source, archive_path)
                item = self.server.register(archive_path, (source.name or "shared-folder") + ".zip", hours,
                                            owned=True, kind="folder", location=source)
                archive_registered = True
            else:
                raise ValueError("只支援一般檔案與資料夾。")
        except FileNotFoundError:
            error_response = (404, "找不到這個路徑，請確認它存在於執行分享程式的這台電腦。")
        except PermissionError:
            error_response = (403, "程式沒有讀取權限。Mac 請確認已允許終端機或 Python 存取該資料夾。")
        except (ValueError, UnicodeError, RuntimeError) as exc:
            error_response = (400, str(exc))
        except OSError:
            error_response = (400, "無法讀取路徑或建立 ZIP，請檢查權限、可用空間與檔案是否仍存在。")
        finally:
            if archive_path and not archive_registered:
                archive_path.unlink(missing_ok=True)
        if error_response:
            return self.error(*error_response)
        return self.reply(201, public_item(item))

    def do_DELETE(self):
        if not self.authorized():
            return
        parts = urlsplit(self.path).path.strip("/").split("/")
        if len(parts) != 4 or parts[:3] != ["api", "host", "files"]:
            return self.error(404, "找不到此操作。")
        removed = self.server.remove(parts[3])
        return self.reply(200 if removed else 404, {"removed": removed})


def main():
    parser = argparse.ArgumentParser(description="Share Mac or Windows files over your local network.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--ip", help="Override the LAN IPv4 address advertised in QR codes.")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--upload-dir", default=str(ROOT / "uploads"), help="Folder for permanently saved LAN uploads (default: uploads next to app.py).")
    args = parser.parse_args()
    addresses = None
    if args.ip:
        try:
            addr = ipaddress.ip_address(args.ip)
            if addr.version != 4 or addr.is_loopback or addr.is_unspecified or addr.is_link_local or addr.is_multicast:
                raise ValueError
            addresses = [str(addr)]
        except ValueError:
            parser.error("--ip must be a usable LAN IPv4 address, e.g. 192.168.1.20")
    with tempfile.TemporaryDirectory(prefix="lan-file-share-") as storage:
        try:
            server = ShareServer(("0.0.0.0", args.port), storage, addresses, args.upload_dir)
        except OSError as exc:
            print(f"Cannot start on port {args.port}: {exc}\nTry: python app.py --port 8766", flush=True)
            return 1
        local_url = f"http://127.0.0.1:{server.server_port}"
        print(f"\nLAN File Share\nManage: {local_url}\nLAN IPs: {', '.join(server.addresses) or 'None found'}\nSaved uploads: {server.upload_storage}\nKeep this window open. Press Ctrl+C to stop.\n", flush=True)
        if not args.no_browser:
            webbrowser.open(local_url)
        try:
            server.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            print("\nSharing stopped.", flush=True)
        finally:
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
