"""Exercise real HTTP upload/download, QR payload, and management boundaries."""
import hashlib
import http.client
import io
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote
from xml.etree import ElementTree
import zipfile

import app


class ShareIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="lan-share-tests-")
        cls.saved = tempfile.TemporaryDirectory(prefix="lan-share-saved-tests-")
        cls.server = app.ShareServer(("127.0.0.1", 0), cls.temp.name, ["192.168.1.42"], cls.saved.name)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()
        cls.saved.cleanup()

    def request(self, method, path, body=None, admin=False, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        request_headers = {"X-Admin-Token": self.server.admin_token} if admin else {}
        request_headers.update(headers or {})
        conn.request(method, path, body=body, headers=request_headers)
        result = conn.getresponse()
        output = result.status, dict(result.getheaders()), result.read()
        conn.close()
        return output

    def upload(self, data=b"test contents", name="測試 # & <report>.txt", hours=24):
        import json
        status, _, body = self.request("POST", f"/api/host/files?name={quote(name)}&hours={hours}", data, admin=True)
        self.assertEqual(status, 201, body)
        return json.loads(body)

    def share_path(self, path, hours=24):
        status, _, body = self.request("POST", "/api/host/path", json.dumps({"path": str(path), "hours": hours}).encode(), admin=True)
        self.assertEqual(status, 201, body)
        return json.loads(body)

    def lan_upload(self, data=b"from phone", name="手機照片.jpg"):
        status, _, body = self.request("POST", "/api/files?name=" + quote(name), data,
                                      headers={"Host": "192.168.1.42", "Origin": "http://192.168.1.42",
                                               "X-Client-Token": self.server.client_token})
        self.assertEqual(status, 201, body)
        return json.loads(body)

    def test_lan_upload_is_saved_downloadable_and_revocation_keeps_file(self):
        payload = bytes(range(256)) * 8193
        item = self.lan_upload(payload)
        self.assertEqual(item["kind"], "saved")
        self.assertIsNone(item["expires_at"])
        self.assertNotIn("path", item)
        saved_path = self.server.files[item["token"]]["path"]
        self.assertEqual(saved_path, Path(self.saved.name) / item["token"] / item["name"])
        self.assertEqual(list(saved_path.parent.iterdir()), [saved_path])
        self.assertFalse((Path(self.temp.name) / item["token"]).exists())
        self.assertEqual(self.request("GET", "/download/" + item["token"])[2], payload)
        self.assertIn(item, json.loads(self.request("GET", "/api/files")[2])["files"])
        self.assertEqual(self.request("GET", "/download/" + item["token"], headers={"Range": "bytes=1048570-1048580"})[2], payload[1048570:1048581])
        self.assertEqual(self.request("DELETE", "/api/host/files/" + item["token"], admin=True)[0], 200)
        self.assertEqual(saved_path.read_bytes(), payload)
        self.assertEqual(self.request("GET", "/download/" + item["token"])[0], 404)
        before = set(saved_path.parent.iterdir())
        reshared = self.share_path(saved_path)
        self.assertEqual(reshared["kind"], "direct")
        self.assertEqual(before, set(saved_path.parent.iterdir()))
        self.assertEqual(self.server.files[reshared["token"]]["path"], saved_path)
        self.server.remove(reshared["token"])

    def test_saved_upload_restart_keeps_file_without_restoring_share(self):
        with tempfile.TemporaryDirectory(prefix="lan-share-restart-") as root:
            saved = Path(root) / "saved"
            with tempfile.TemporaryDirectory(dir=root) as transient:
                first = app.ShareServer(("127.0.0.1", 0), transient, [], saved)
                thread = threading.Thread(target=first.serve_forever, daemon=True)
                thread.start()
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", first.server_port, timeout=10)
                    conn.request("POST", "/api/files?name=retained.txt", b"keep me",
                                 {"X-Client-Token": first.client_token})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 201)
                    item = json.loads(response.read())
                    conn.close()
                    saved_path = first.files[item["token"]]["path"]
                finally:
                    first.shutdown()
                    first.server_close()
                    thread.join()
            self.assertEqual(saved_path.read_bytes(), b"keep me")
            with tempfile.TemporaryDirectory(dir=root) as transient:
                second = app.ShareServer(("127.0.0.1", 0), transient, [], saved)
                try:
                    self.assertEqual(second.files, {})
                    self.assertNotEqual(first.client_token, second.client_token)
                    self.assertEqual(saved_path.read_bytes(), b"keep me")
                finally:
                    second.server_close()

    def test_saved_upload_names_do_not_overwrite_or_escape_storage(self):
        first = self.lan_upload(b"first", "same.txt")
        second = self.lan_upload(b"second", "same.txt")
        first_path = self.server.files[first["token"]]["path"]
        second_path = self.server.files[second["token"]]["path"]
        self.assertNotEqual(first_path, second_path)
        self.assertEqual(first_path.read_bytes(), b"first")
        self.assertEqual(second_path.read_bytes(), b"second")
        for name in ("../../outside.txt", "CON.txt", "a<>:bad?.txt", ".", "中" * 100 + ".txt"):
            item = self.lan_upload(b"safe", name)
            path = self.server.files[item["token"]]["path"]
            self.assertTrue(path.resolve().is_relative_to(Path(self.saved.name).resolve()))
            self.assertEqual(path.read_bytes(), b"safe")
        empty = self.lan_upload(b"", "empty.txt")
        self.assertEqual(self.request("GET", "/download/" + empty["token"])[2], b"")

    def test_saved_upload_expiry_or_change_keeps_saved_file(self):
        for change in (False, True):
            item = self.lan_upload()
            entry = self.server.files[item["token"]]
            if change:
                entry["path"].write_bytes(b"edited on host")
            else:
                entry["expires_at"] = time.time() - 1
            self.assertEqual(self.request("GET", "/download/" + item["token"])[0], 404)
            self.assertTrue(entry["path"].exists())

    def test_client_page_has_upload_controls_and_keeps_admin_credentials_private(self):
        lan = {"Host": "192.168.1.42"}
        status, _, page = self.request("GET", "/space", headers=lan)
        self.assertEqual(status, 200)
        self.assertIn(b'id="dropzone"', page)
        self.assertIn(b'type="file"', page)
        self.assertIn(b'role="tablist"', page)
        self.assertIn(b'aria-controls="text-transfer"', page)
        self.assertIn(self.server.client_token.encode(), page)
        self.assertNotIn(self.server.admin_token.encode(), page)
        self.assertNotIn(b"__", page)
        for old, target in (("/downloads", "/space"), ("/uploads", "/space"), ("/text", "/space#text")):
            status, headers, body = self.request("GET", old, headers=lan)
            self.assertEqual((status, headers["Location"], body), (302, target, b""))
        self.assertEqual(self.request("HEAD", "/uploads", headers=lan)[2], b"")
        for name in ("common.js", "client.js", "text.js", "style.css"):
            status, _, body = self.request("GET", "/static/" + name, headers=lan)
            self.assertEqual(status, 200, name)
            self.assertNotIn(self.server.admin_token.encode(), body)
        for name in ("/static/host.html", "/static/app.py", "/uploads.js", "/downloads.js", "/style.css"):
            self.assertEqual(self.request("GET", name, headers=lan)[0], 404, name)
        public = self.request("GET", "/api/files", headers=lan)[2]
        self.assertNotIn(str(self.server.upload_storage).encode(), public)
        admin = json.loads(self.request("GET", "/api/host/state", admin=True)[2])
        self.assertEqual(admin["upload_directory"], str(self.server.upload_storage))

    def test_public_upload_requires_its_own_token_and_same_origin(self):
        before = set(self.server.files)
        for headers in ({}, {"X-Admin-Token": self.server.admin_token},
                        {"X-Client-Token": "wrong"},
                        {"X-Client-Token": self.server.client_token, "Origin": "http://other.example"}):
            self.assertEqual(self.request("POST", "/api/files?name=bad.txt", b"bad", headers=headers)[0], 403)
        self.assertEqual(before, set(self.server.files))
        self.assertEqual(self.request("POST", "/api/host/files?name=bad.txt", b"bad",
                                      headers={"X-Client-Token": self.server.client_token})[0], 403)
        self.assertEqual(self.request("POST", "/api/files?name=bad%00.txt", b"bad",
                                      headers={"X-Client-Token": self.server.client_token})[0], 400)

    def test_saved_upload_disk_full_and_write_failure_do_not_publish(self):
        before_files = set(self.server.files)
        before_paths = set(Path(self.saved.name).iterdir())
        headers = {"X-Client-Token": self.server.client_token}
        with patch.object(app.shutil, "disk_usage", return_value=Mock(free=64 * 1024 * 1024)):
            self.assertEqual(self.request("POST", "/api/files?name=full.txt", b"x", headers=headers)[0], 413)
        with patch.object(app.Path, "rename", side_effect=OSError("disk error")):
            self.assertEqual(self.request("POST", "/api/files?name=failed.txt", b"x", headers=headers)[0], 400)
        self.assertEqual(before_files, set(self.server.files))
        self.assertEqual(before_paths, set(Path(self.saved.name).iterdir()))

    def test_interrupted_saved_upload_removes_partial_without_touching_completed(self):
        completed = self.lan_upload()
        before_files = set(self.server.files)
        before_paths = set(Path(self.saved.name).rglob("*"))
        sock = socket.create_connection(("127.0.0.1", self.server.server_port), timeout=10)
        request = (f"POST /api/files?name=partial.txt HTTP/1.1\r\nHost: 192.168.1.42\r\n"
                   f"X-Client-Token: {self.server.client_token}\r\nContent-Length: 10000000000\r\n\r\npartial").encode()
        with patch.object(app.shutil, "disk_usage", return_value=Mock(free=20 * 1024**3)):
            sock.sendall(request)
            sock.shutdown(socket.SHUT_WR)
            response = b""
            while chunk := sock.recv(4096):
                response += chunk
            sock.close()
        self.assertIn(b"400 Bad Request", response)
        self.assertEqual(before_files, set(self.server.files))
        self.assertEqual(before_paths, set(Path(self.saved.name).rglob("*")))
        self.assertTrue(self.server.files[completed["token"]]["path"].exists())

    def test_direct_path_keeps_original_and_does_not_copy_or_leak_path(self):
        with tempfile.TemporaryDirectory(prefix="lan-share-source-") as source_dir:
            source = Path(source_dir) / "原始 檔案.txt"
            source.write_bytes(b"original data")
            before = set(Path(self.temp.name).iterdir())
            item = self.share_path('"' + str(source) + '"')
            self.assertEqual(item["kind"], "direct")
            self.assertNotIn("path", item)
            self.assertNotIn("fingerprint", item)
            self.assertEqual(before, set(Path(self.temp.name).iterdir()))
            self.assertEqual(self.request("GET", "/download/" + item["token"])[2], b"original data")
            self.assertEqual(self.request("DELETE", "/api/host/files/" + item["token"], admin=True)[0], 200)
            self.assertEqual(source.read_bytes(), b"original data")
            self.assertEqual(self.request("GET", "/download/" + item["token"])[0], 404)

    def test_changed_and_expired_direct_sources_keep_original(self):
        with tempfile.TemporaryDirectory(prefix="lan-share-source-") as source_dir:
            source = Path(source_dir) / "file.txt"
            source.write_bytes(b"before")
            item = self.share_path(source.as_uri())
            source.write_bytes(b"changed contents")
            self.assertEqual(self.request("GET", "/download/" + item["token"])[0], 404)
            self.assertEqual(source.read_bytes(), b"changed contents")
            item = self.share_path(source)
            self.server.files[item["token"]]["expires_at"] = time.time() - 1
            self.assertEqual(self.request("GET", "/s/" + item["token"])[0], 404)
            self.assertTrue(source.exists())
            item = self.share_path(source)
            source.unlink()
            self.assertEqual(self.request("GET", "/download/" + item["token"])[0], 404)

    def test_folder_zip_preserves_tree_empty_dirs_and_original(self):
        with tempfile.TemporaryDirectory(prefix="lan-share-folder-") as source_dir:
            root = Path(source_dir) / "資料 夾"
            (root / "子目錄").mkdir(parents=True)
            (root / "空目錄").mkdir()
            source = root / "子目錄" / "中文.txt"
            source.write_bytes(b"zip contents")
            item = self.share_path(root)
            self.assertEqual(item["kind"], "folder")
            self.assertEqual(item["name"], "資料 夾.zip")
            status, _, data = self.request("GET", "/download/" + item["token"])
            self.assertEqual(status, 200)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                self.assertEqual(archive.read("資料 夾/子目錄/中文.txt"), b"zip contents")
                self.assertIn("資料 夾/空目錄/", archive.namelist())
                self.assertFalse(any(name.startswith("/") or ".." in name.split("/") for name in archive.namelist()))
            self.request("DELETE", "/api/host/files/" + item["token"], admin=True)
            self.assertEqual(source.read_bytes(), b"zip contents")

    def test_folder_symlink_is_skipped(self):
        with tempfile.TemporaryDirectory(prefix="lan-share-symlink-") as source_dir:
            root = Path(source_dir) / "folder"
            root.mkdir()
            secret = Path(source_dir) / "outside.txt"
            secret.write_text("outside", encoding="utf-8")
            link = root / "link.txt"
            try:
                link.symlink_to(secret)
            except OSError:
                self.skipTest("Creating symlinks requires privileges on this Windows host.")
            item = self.share_path(root)
            with zipfile.ZipFile(io.BytesIO(self.request("GET", "/download/" + item["token"])[2])) as archive:
                self.assertNotIn("folder/link.txt", archive.namelist())

    def test_path_requires_local_admin_and_rejects_invalid_input(self):
        data = json.dumps({"path": str(Path(__file__).resolve())}).encode()
        self.assertEqual(self.request("POST", "/api/host/path", data)[0], 403)
        self.assertEqual(self.request("POST", "/api/host/path", data, admin=True, headers={"Host": "192.168.1.42"})[0], 403)
        self.assertEqual(self.request("POST", "/api/host/path", data, admin=True, headers={"Origin": "http://other.example"})[0], 403)
        for path in ("relative.txt", "file://other.example/share/file.txt", "bad\x00name"):
            body = json.dumps({"path": path}).encode()
            self.assertEqual(self.request("POST", "/api/host/path", body, admin=True)[0], 400)
        body = json.dumps({"path": str(Path(self.temp.name) / "missing.txt")}).encode()
        self.assertEqual(self.request("POST", "/api/host/path", body, admin=True)[0], 404)
        self.assertEqual(self.request("POST", "/api/host/path", b"[]", admin=True)[0], 400)
        self.assertEqual(self.request("POST", "/api/host/path", b"{}" * 10000, admin=True)[0], 400)

    def test_failed_folder_packaging_removes_partial_zip(self):
        with tempfile.TemporaryDirectory(prefix="lan-share-source-") as source_dir:
            before = set(Path(self.temp.name).iterdir())
            def fail(folder, destination):
                destination.write_bytes(b"partial zip")
                raise PermissionError("denied")
            cleanup_at_response = []
            original_error = app.Handler.error
            def record_response(handler, status, message):
                cleanup_at_response.append(set(Path(self.temp.name).iterdir()))
                return original_error(handler, status, message)
            with patch.object(app, "create_folder_zip", side_effect=fail), patch.object(app.Handler, "error", record_response):
                body = json.dumps({"path": source_dir}).encode()
                self.assertEqual(self.request("POST", "/api/host/path", body, admin=True)[0], 403)
            self.assertEqual(cleanup_at_response, [before])
            self.assertEqual(before, set(Path(self.temp.name).iterdir()))

    def test_management_is_local_and_authenticated(self):
        self.assertEqual(self.request("GET", "/api/host/state")[0], 403)
        self.assertEqual(self.request("GET", "/api/host/state", admin=True, headers={"Host": "attacker.example"})[0], 403)
        self.assertEqual(self.request("DELETE", "/api/host/files/missing", admin=True, headers={"Origin": "http://attacker.example"})[0], 403)
        status, _, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.server.admin_token.encode(), body)
        # LAN devices that open the bare address land on the client page, never the host page.
        status, headers, body = self.request("GET", "/", headers={"Host": "192.168.1.42"})
        self.assertEqual((status, headers["Location"]), (302, "/space"))
        self.assertNotIn(self.server.admin_token.encode(), body)
        self.assertEqual(self.request("POST", "/api/host/files/missing/reveal", admin=True,
                                      headers={"Host": "192.168.1.42"})[0], 403)

    def test_binary_download_unicode_filename_and_escaped_page(self):
        payload = bytes(range(256)) * 8192
        item = self.upload(payload)
        status, headers, body = self.request("GET", "/download/" + item["token"], headers={"Host": "192.168.1.42"})
        self.assertEqual(status, 200)
        self.assertEqual(hashlib.sha256(body).digest(), hashlib.sha256(payload).digest())
        self.assertIn("filename*=UTF-8''" + quote(item["name"], safe=""), headers["Content-Disposition"])
        self.assertEqual(int(headers["Content-Length"]), len(payload))
        status, _, page = self.request("GET", "/s/" + item["token"])
        self.assertEqual(status, 200)
        self.assertIn(b"&lt;report&gt;", page)
        self.assertNotIn(b"<report>", page)
        status, headers, data = self.request("HEAD", "/download/" + item["token"])
        self.assertEqual(status, 200)
        self.assertEqual(data, b"")
        self.assertEqual(int(headers["Content-Length"]), len(payload))

    def test_range_resume_and_empty_files(self):
        item = self.upload(b"0123456789")
        url = "/download/" + item["token"]
        status, headers, body = self.request("GET", url, headers={"Range": "bytes=3-6"})
        self.assertEqual((status, body), (206, b"3456"))
        self.assertEqual(headers["Content-Range"], "bytes 3-6/10")
        self.assertEqual(self.request("GET", url, headers={"Range": "bytes=-3"})[2], b"789")
        self.assertEqual(self.request("GET", url, headers={"Range": "bytes=100-"})[0], 416)
        self.assertEqual(self.request("GET", url, headers={"Range": "bytes=-0"})[0], 416)
        empty = self.upload(b"", "empty.txt")
        self.assertEqual(self.request("GET", "/download/" + empty["token"])[2], b"")

    def test_qr_contains_lan_link_and_uses_local_svg(self):
        from unittest.mock import patch
        item = self.upload()
        with patch.object(app.qrcode, "make", wraps=app.qrcode.make) as make:
            status, headers, data = self.request("GET", f'/api/host/qr?host=192.168.1.42&token={item["token"]}', admin=True)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "image/svg+xml")
            self.assertTrue(ElementTree.fromstring(data).tag.endswith("svg"))
            make.assert_called_once()
            self.assertEqual(make.call_args.args[0], f'http://192.168.1.42:{self.server.server_port}/s/{item["token"]}')
        self.assertEqual(self.request("GET", f'/api/host/qr?host=attacker.example&token={item["token"]}', admin=True)[0], 400)
        self.assertEqual(self.request("GET", "/api/host/qr?host=192.168.1.42&token=missing", admin=True)[0], 404)

    def test_revocation_expiry_and_path_traversal(self):
        item = self.upload(name="../../safe.txt")
        self.assertEqual(item["name"], "safe.txt")
        self.assertEqual(self.request("DELETE", "/api/host/files/" + item["token"], admin=True)[0], 200)
        self.assertEqual(self.request("GET", "/download/" + item["token"])[0], 404)
        self.assertFalse((Path(self.temp.name) / item["token"]).exists())
        item = self.upload()
        self.server.files[item["token"]]["expires_at"] = time.time() - 1
        self.assertEqual(self.request("GET", "/s/" + item["token"])[0], 404)
        self.assertFalse((Path(self.temp.name) / item["token"]).exists())
        self.assertEqual(self.request("GET", "/static/../../app.py")[0], 404)
        self.assertEqual(self.request("POST", "/api/host/files?name=bad&hours=-1", b"x", admin=True)[0], 400)

    def test_public_download_space_lists_files_without_management_access(self):
        item = self.upload(b"space download", name='空間 <report> & "檔案".txt')
        lan = {"Host": "192.168.1.42"}
        status, headers, page = self.request("GET", "/space", headers=lan)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertNotIn(self.server.admin_token.encode(), page)
        self.assertNotIn(b"admin-token", page)
        status, headers, body = self.request("GET", "/api/files", headers=lan)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        data = json.loads(body)
        self.assertEqual(set(data), {"files"})
        shared = next(file for file in data["files"] if file["token"] == item["token"])
        self.assertEqual(shared, item)
        self.assertNotIn("path", shared)
        self.assertNotIn("location", shared)
        self.assertNotIn("fingerprint", shared)
        self.assertNotIn(self.server.admin_token.encode(), body)
        self.assertNotIn(str(Path(self.temp.name)).encode(), body)
        self.assertEqual(self.request("GET", "/download/" + shared["token"], headers=lan)[2], b"space download")
        self.assertEqual(self.request("GET", "/s/" + shared["token"], headers=lan)[0], 200)
        self.assertEqual(self.request("GET", "/api/host/state", headers=lan)[0], 403)
        self.assertEqual(self.request("DELETE", "/api/host/files/" + shared["token"], headers=lan)[0], 403)
        self.assertEqual(self.request("POST", "/api/host/files?name=no.txt", b"no", headers=lan)[0], 403)
        self.assertEqual(self.request("HEAD", "/space", headers=lan)[2], b"")

    def test_download_space_empty_and_file_lifecycle(self):
        def listed_tokens():
            status, _, body = self.request("GET", "/api/files")
            self.assertEqual(status, 200)
            return {file["token"] for file in json.loads(body)["files"]}

        with patch.dict(self.server.files, clear=True):
            self.assertEqual(listed_tokens(), set())
            active = self.upload(b"active", hours=0)
            expired = self.upload(b"expired")
            revoked = self.upload(b"revoked")
            missing = self.upload(b"missing")
            self.server.files[expired["token"]]["expires_at"] = time.time() - 1
            self.request("DELETE", "/api/host/files/" + revoked["token"], admin=True)
            self.server.files[missing["token"]]["path"].unlink()
            with tempfile.TemporaryDirectory(prefix="lan-share-space-") as source_dir:
                source = Path(source_dir) / "source.txt"
                source.write_bytes(b"original")
                direct = self.share_path(source)
                folder = self.share_path(source_dir)
                self.assertEqual(listed_tokens(), {active["token"], direct["token"], folder["token"]})
                source.write_bytes(b"changed contents")
                self.assertEqual(listed_tokens(), {active["token"], folder["token"]})
                self.assertTrue(source.exists())
            self.server.remove(active["token"])
            self.server.remove(folder["token"])
            self.assertEqual(listed_tokens(), set())

    def test_space_qr_points_to_lan_client_page(self):
        with patch.object(app.qrcode, "make", wraps=app.qrcode.make) as make:
            status, headers, data = self.request("GET", "/api/host/qr?host=192.168.1.42", admin=True)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "image/svg+xml")
            self.assertTrue(ElementTree.fromstring(data).tag.endswith("svg"))
            make.assert_called_once()
            self.assertEqual(make.call_args.args[0], f"http://192.168.1.42:{self.server.server_port}/space")
        self.assertEqual(self.request("GET", "/api/host/qr?host=192.168.1.42")[0], 403)
        self.assertEqual(self.request("GET", "/api/host/qr?host=attacker.example", admin=True)[0], 400)
        self.assertEqual(self.request("GET", "/api/host/qr", admin=True)[0], 400)

    def test_host_state_reports_location_for_every_kind(self):
        def location(token):
            files = json.loads(self.request("GET", "/api/host/state", admin=True)[2])["files"]
            return next(file["location"] for file in files if file["token"] == token)

        copy = self.upload(b"copy")
        self.assertEqual(location(copy["token"]), str(Path(self.temp.name) / copy["token"]))
        saved = self.lan_upload(b"phone", "相片.jpg")
        self.assertEqual(location(saved["token"]), str(Path(self.saved.name) / saved["token"] / "相片.jpg"))
        with tempfile.TemporaryDirectory(prefix="lan-share-location-") as source_dir:
            source = Path(source_dir).resolve() / "a.txt"
            source.write_bytes(b"a")
            direct = self.share_path(source)
            folder = self.share_path(source_dir)
            self.assertEqual(location(direct["token"]), str(source))
            self.assertEqual(location(folder["token"]), str(Path(source_dir).resolve()))
            for item in (copy, saved, direct, folder):
                self.server.remove(item["token"])

    def test_reveal_opens_file_manager_for_shared_item_only(self):
        item = self.upload(b"reveal me")
        with patch.object(app, "reveal_in_file_manager") as reveal:
            self.assertEqual(self.request("POST", f'/api/host/files/{item["token"]}/reveal', admin=True)[0], 200)
            reveal.assert_called_once_with(str(Path(self.temp.name) / item["token"]))
            self.assertEqual(self.request("POST", "/api/host/files/missing/reveal", admin=True)[0], 404)
            self.assertEqual(self.request("POST", f'/api/host/files/{item["token"]}/reveal')[0], 403)
            self.assertEqual(self.request("POST", f'/api/host/files/{item["token"]}/reveal',
                                          headers={"X-Client-Token": self.server.client_token})[0], 403)
            reveal.assert_called_once()
        with patch.object(app, "reveal_in_file_manager", side_effect=OSError):
            self.assertEqual(self.request("POST", f'/api/host/files/{item["token"]}/reveal', admin=True)[0], 500)
        self.server.remove(item["token"])

    def test_interrupted_upload_does_not_publish_or_leave_copy(self):
        before_files = set(self.server.files)
        before_paths = set(Path(self.temp.name).iterdir())
        sock = socket.create_connection(("127.0.0.1", self.server.server_port), timeout=10)
        request = (f"POST /api/host/files?name=partial.txt HTTP/1.1\r\nHost: 127.0.0.1:{self.server.server_port}\r\n"
                   f"X-Admin-Token: {self.server.admin_token}\r\nContent-Length: 10000\r\n\r\npartial").encode()
        sock.sendall(request)
        sock.shutdown(socket.SHUT_WR)
        while sock.recv(4096):
            pass
        sock.close()
        self.assertEqual(before_files, set(self.server.files))
        self.assertEqual(before_paths, set(Path(self.temp.name).iterdir()))


class MacNetworkTests(unittest.TestCase):
    @patch.object(app.sys, "platform", "darwin")
    @patch.object(app.socket, "gethostbyname_ex", return_value=("mac.local", [], ["127.0.0.1", "192.168.1.11"]))
    @patch.object(app.subprocess, "run")
    def test_mac_default_interface_has_priority(self, run, lookup):
        run.side_effect = [
            Mock(stdout="   route to: default\n    interface: en1\n"),
            Mock(stdout="192.168.1.20\n"),
            Mock(stdout="lo0: flags\n inet 127.0.0.1 netmask 0xff000000\nen0: flags\n inet 10.0.0.3 netmask 0xffffff00\nen1: flags\n inet 192.168.1.20 netmask 0xffffff00\n inet 169.254.1.2\n"),
        ]
        self.assertEqual(app.lan_addresses(), ["192.168.1.20", "10.0.0.3", "192.168.1.11"])
        self.assertEqual(run.call_args_list[1].args[0], ["/usr/sbin/ipconfig", "getifaddr", "en1"])

    @patch.object(app.sys, "platform", "darwin")
    @patch.object(app.socket, "gethostbyname_ex", side_effect=OSError)
    @patch.object(app.subprocess, "run")
    def test_mac_ifconfig_fallback_without_default_route(self, run, lookup):
        run.side_effect = [OSError("no route"), Mock(stdout="en7: flags\n inet 192.168.50.2 netmask 0xffffff00\n")]
        self.assertEqual(app.lan_addresses(), ["192.168.50.2"])


class LinuxNetworkTests(unittest.TestCase):
    @patch.object(app.sys, "platform", "linux")
    @patch.object(app.socket, "gethostbyname_ex", return_value=("ubuntu", [], ["127.0.1.1"]))
    @patch.object(app.subprocess, "run")
    def test_vmware_interface_with_loopback_hostname(self, run, lookup):
        run.side_effect = [
            Mock(stdout="default via 192.168.1.1 dev ens33 proto dhcp metric 100\n"),
            Mock(stdout="2: docker0    inet 172.17.0.1/16 scope global docker0\n"
                        "3: ens33    inet 192.168.1.20/24 brd 192.168.1.255 scope global dynamic ens33\n"
                        "4: ens37    inet 192.168.100.2/24 scope global ens37\n"),
        ]
        self.assertEqual(app.lan_addresses(), ["192.168.1.20", "172.17.0.1", "192.168.100.2"])

    @patch.object(app.sys, "platform", "linux")
    @patch.object(app.socket, "gethostbyname_ex", side_effect=OSError)
    @patch.object(app.subprocess, "run")
    def test_lan_without_default_route(self, run, lookup):
        run.side_effect = [OSError("no route"), Mock(stdout="2: ens33    inet 192.168.50.2/24 scope global ens33\n")]
        self.assertEqual(app.lan_addresses(), ["192.168.50.2"])

    @patch.object(app.sys, "platform", "linux")
    @patch.object(app.socket, "gethostbyname_ex", return_value=("ubuntu", [], ["127.0.1.1", "192.168.50.2"]))
    @patch.object(app.subprocess, "run")
    def test_hostname_fallback_filters_and_deduplicates(self, run, lookup):
        run.side_effect = [
            FileNotFoundError("ip"), FileNotFoundError("ip"),
            Mock(stdout="127.0.0.1 169.254.1.2 192.168.50.2 192.168.50.2 ::1 fe80::1 224.0.0.1\n"),
        ]
        self.assertEqual(app.lan_addresses(), ["192.168.50.2"])

    @patch.object(app.sys, "platform", "linux")
    @patch.object(app.socket, "gethostbyname_ex", return_value=("ubuntu", [], ["192.168.50.2"]))
    @patch.object(app.subprocess, "run")
    def test_command_timeouts_preserve_dns_fallback(self, run, lookup):
        run.side_effect = app.subprocess.TimeoutExpired("ip", 5)
        self.assertEqual(app.lan_addresses(), ["192.168.50.2"])

    @patch.object(app.sys, "platform", "linux")
    @patch.object(app.socket, "gethostbyname_ex", return_value=("ubuntu", [], ["127.0.1.1"]))
    @patch.object(app.subprocess, "run")
    def test_disconnected_vm_has_no_usable_address(self, run, lookup):
        run.side_effect = [Mock(stdout=""), Mock(stdout=""), Mock(stdout="")]
        self.assertEqual(app.lan_addresses(), [])


if __name__ == "__main__":
    unittest.main()
