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
        cls.server = app.ShareServer(("127.0.0.1", 0), cls.temp.name, ["192.168.1.42"])
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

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
        status, _, body = self.request("POST", f"/api/files?name={quote(name)}&hours={hours}", data, admin=True)
        self.assertEqual(status, 201, body)
        return json.loads(body)

    def share_path(self, path, hours=24):
        status, _, body = self.request("POST", "/api/path", json.dumps({"path": str(path), "hours": hours}).encode(), admin=True)
        self.assertEqual(status, 201, body)
        return json.loads(body)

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
            self.assertEqual(self.request("DELETE", "/api/files/" + item["token"], admin=True)[0], 200)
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
            self.request("DELETE", "/api/files/" + item["token"], admin=True)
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
        self.assertEqual(self.request("POST", "/api/path", data)[0], 403)
        self.assertEqual(self.request("POST", "/api/path", data, admin=True, headers={"Host": "192.168.1.42"})[0], 403)
        self.assertEqual(self.request("POST", "/api/path", data, admin=True, headers={"Origin": "http://other.example"})[0], 403)
        for path in ("relative.txt", "file://other.example/share/file.txt", "bad\x00name"):
            body = json.dumps({"path": path}).encode()
            self.assertEqual(self.request("POST", "/api/path", body, admin=True)[0], 400)
        body = json.dumps({"path": str(Path(self.temp.name) / "missing.txt")}).encode()
        self.assertEqual(self.request("POST", "/api/path", body, admin=True)[0], 404)
        self.assertEqual(self.request("POST", "/api/path", b"[]", admin=True)[0], 400)
        self.assertEqual(self.request("POST", "/api/path", b"{}" * 10000, admin=True)[0], 400)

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
                self.assertEqual(self.request("POST", "/api/path", body, admin=True)[0], 403)
            self.assertEqual(cleanup_at_response, [before])
            self.assertEqual(before, set(Path(self.temp.name).iterdir()))

    def test_management_is_local_and_authenticated(self):
        self.assertEqual(self.request("GET", "/api/files")[0], 403)
        self.assertEqual(self.request("GET", "/api/files", admin=True, headers={"Host": "attacker.example"})[0], 403)
        self.assertEqual(self.request("DELETE", "/api/files/missing", admin=True, headers={"Origin": "http://attacker.example"})[0], 403)
        status, _, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.server.admin_token.encode(), body)
        self.assertEqual(self.request("GET", "/", headers={"Host": "192.168.1.42"})[0], 403)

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
            status, headers, data = self.request("GET", f'/qr/{item["token"]}?host=192.168.1.42', admin=True)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "image/svg+xml")
            self.assertTrue(ElementTree.fromstring(data).tag.endswith("svg"))
            make.assert_called_once()
            self.assertEqual(make.call_args.args[0], f'http://192.168.1.42:{self.server.server_port}/s/{item["token"]}')
        self.assertEqual(self.request("GET", f'/qr/{item["token"]}?host=attacker.example', admin=True)[0], 400)

    def test_revocation_expiry_and_path_traversal(self):
        item = self.upload(name="../../safe.txt")
        self.assertEqual(item["name"], "safe.txt")
        self.assertEqual(self.request("DELETE", "/api/files/" + item["token"], admin=True)[0], 200)
        self.assertEqual(self.request("GET", "/download/" + item["token"])[0], 404)
        self.assertFalse((Path(self.temp.name) / item["token"]).exists())
        item = self.upload()
        self.server.files[item["token"]]["expires_at"] = time.time() - 1
        self.assertEqual(self.request("GET", "/s/" + item["token"])[0], 404)
        self.assertFalse((Path(self.temp.name) / item["token"]).exists())
        self.assertEqual(self.request("GET", "/static/../../app.py")[0], 404)
        self.assertEqual(self.request("POST", "/api/files?name=bad&hours=-1", b"x", admin=True)[0], 400)

    def test_public_download_space_lists_files_without_management_access(self):
        item = self.upload(b"space download", name='空間 <report> & "檔案".txt')
        lan = {"Host": "192.168.1.42"}
        status, headers, page = self.request("GET", "/downloads", headers=lan)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertNotIn(self.server.admin_token.encode(), page)
        self.assertNotIn(b"admin-token", page)
        status, headers, body = self.request("GET", "/api/downloads", headers=lan)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        data = json.loads(body)
        self.assertEqual(set(data), {"files"})
        shared = next(file for file in data["files"] if file["token"] == item["token"])
        self.assertEqual(shared, item)
        self.assertNotIn("path", shared)
        self.assertNotIn("fingerprint", shared)
        self.assertNotIn(self.server.admin_token.encode(), body)
        self.assertEqual(self.request("GET", "/download/" + shared["token"], headers=lan)[2], b"space download")
        self.assertEqual(self.request("GET", "/s/" + shared["token"], headers=lan)[0], 200)
        self.assertEqual(self.request("GET", "/api/files", headers=lan)[0], 403)
        self.assertEqual(self.request("DELETE", "/api/files/" + shared["token"], headers=lan)[0], 403)
        self.assertEqual(self.request("POST", "/api/files?name=no.txt", b"no", headers=lan)[0], 403)
        status, _, script = self.request("GET", "/downloads.js", headers=lan)
        self.assertEqual(status, 200)
        self.assertNotIn(self.server.admin_token.encode(), script)
        self.assertEqual(self.request("HEAD", "/downloads", headers=lan)[2], b"")

    def test_download_space_empty_and_file_lifecycle(self):
        def listed_tokens():
            status, _, body = self.request("GET", "/api/downloads")
            self.assertEqual(status, 200)
            return {file["token"] for file in json.loads(body)["files"]}

        with patch.dict(self.server.files, clear=True):
            self.assertEqual(listed_tokens(), set())
            active = self.upload(b"active", hours=0)
            expired = self.upload(b"expired")
            revoked = self.upload(b"revoked")
            missing = self.upload(b"missing")
            self.server.files[expired["token"]]["expires_at"] = time.time() - 1
            self.request("DELETE", "/api/files/" + revoked["token"], admin=True)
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

    def test_download_space_qr_points_to_lan_space(self):
        with patch.object(app.qrcode, "make", wraps=app.qrcode.make) as make:
            status, headers, data = self.request("GET", "/downloads/qr?host=192.168.1.42", admin=True)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "image/svg+xml")
            self.assertTrue(ElementTree.fromstring(data).tag.endswith("svg"))
            make.assert_called_once()
            self.assertEqual(make.call_args.args[0], f"http://192.168.1.42:{self.server.server_port}/downloads")
        self.assertEqual(self.request("GET", "/downloads/qr?host=192.168.1.42")[0], 403)
        self.assertEqual(self.request("GET", "/downloads/qr?host=attacker.example", admin=True)[0], 400)
        self.assertEqual(self.request("GET", "/downloads/qr", admin=True)[0], 400)

    def test_interrupted_upload_does_not_publish_or_leave_copy(self):
        before_files = set(self.server.files)
        before_paths = set(Path(self.temp.name).iterdir())
        sock = socket.create_connection(("127.0.0.1", self.server.server_port), timeout=10)
        request = (f"POST /api/files?name=partial.txt HTTP/1.1\r\nHost: 127.0.0.1:{self.server.server_port}\r\n"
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
