"""Language selection: Chinese browsers get Chinese, everything else gets English."""
import http.client
import json
import re
import tempfile
import threading
import unittest

import app


class LanguageChoiceTests(unittest.TestCase):
    def test_pick_language(self):
        cases = {
            None: "en", "": "en", "*": "en",
            "zh-TW,zh;q=0.9,en-US;q=0.8": "zh", "zh-CN": "zh", "ZH-hant": "zh", "zh": "zh",
            "en-US,en;q=0.9": "en", "ja-JP,ja;q=0.9,zh-TW;q=0.8": "en", "fr": "en",
            "en;q=0.5,zh-TW;q=0.9": "zh", "zh-TW;q=0.1,de;q=0.8": "en", "zh-TW;q=bad,en;q=0.5": "en",
        }
        for header, expected in cases.items():
            self.assertEqual(app.pick_language(header), expected, header)

    def test_locales_have_identical_keys_and_cover_templates(self):
        self.assertEqual(set(app.LOCALES["zh"]), set(app.LOCALES["en"]))
        for name in ("host.html", "client.html", "text-panel.html"):
            text = (app.ROOT / "static" / name).read_text(encoding="utf-8")
            for key in app.TEMPLATE_KEY.findall(text):
                self.assertIn(key, app.LOCALES["en"], f"{name}: {key}")
        for lang in ("zh", "en"):
            for key, value in app.LOCALES[lang].items():
                self.assertTrue(value.strip() or key == "keys_mobile", f"{lang}: {key}")
        # Every error key used by the server has a translation.
        source = (app.ROOT / "app.py").read_text(encoding="utf-8")
        for key in set(re.findall(r'"(err\.\w+)"', source)):
            self.assertIn(key, app.LOCALES["en"], key)


class LanguageIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="lan-i18n-tests-")
        cls.server = app.ShareServer(("127.0.0.1", 0), cls.temp.name, ["192.168.1.42"], cls.temp.name)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def get(self, path, language=None, method="GET", headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        request_headers = dict(headers or {})
        if language:
            request_headers["Accept-Language"] = language
        conn.request(method, path, body, request_headers)
        response = conn.getresponse()
        result = response.status, dict(response.getheaders()), response.read().decode("utf-8")
        conn.close()
        return result

    def strings(self, page):
        block = re.search(r'<script id="i18n" type="application/json">(.*?)</script>', page, re.S).group(1)
        return json.loads(block)

    def test_pages_follow_browser_language(self):
        for path in ("/", "/space"):
            for language, lang_attr, sample in ((None, "en", "Shared conversation"), ("en-GB", "en", "Send text"),
                                                ("ja", "en", "Send text"), ("zh-TW,zh;q=0.9", "zh-Hant", "傳送文字")):
                status, headers, page = self.get(path, language)
                self.assertEqual(status, 200)
                self.assertIn(f'<html lang="{lang_attr}">', page)
                self.assertIn(sample, page)
                self.assertNotIn("{{", page)
                self.assertNotIn("__I18N__", page)
                self.assertEqual(headers["Vary"], "Accept-Language")
                self.assertEqual(self.strings(page)["lang"], lang_attr)
        _, _, english = self.get("/space", "en")
        self.assertIsNone(re.search(r"[一-鿿]", english.split('<script id="i18n"')[0] + english.split("</script>", 2)[-1]))

    def test_script_strings_are_localized_and_cannot_break_out(self):
        _, _, page = self.get("/space", "en")
        self.assertEqual(self.strings(page)["copy"], "Copy")
        _, _, page = self.get("/space", "zh-TW")
        self.assertEqual(self.strings(page)["copy"], "複製")
        block = page.split('<script id="i18n" type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<", block)

    def test_api_errors_and_download_page_are_translated(self):
        _, _, body = self.get("/api/host/state", "en")
        self.assertEqual(json.loads(body)["error"], app.LOCALES["en"]["err.host_only"])
        _, _, body = self.get("/api/host/state", "zh-TW")
        self.assertEqual(json.loads(body)["error"], app.LOCALES["zh"]["err.host_only"])
        admin = {"X-Admin-Token": self.server.admin_token, "Content-Type": "application/json"}
        _, _, body = self.get("/api/host/path", "fr", "POST", admin, b"not json")
        self.assertEqual(json.loads(body)["error"], app.LOCALES["en"]["err.path_data"])
        _, _, body = self.get("/api/host/path", "en", "POST", admin, json.dumps({"path": "relative.txt"}).encode())
        self.assertEqual(json.loads(body)["error"], app.LOCALES["en"]["err.path_relative"])
        status, _, page = self.get("/s/missing", "en")
        self.assertEqual(status, 404)
        self.assertIn("This share has ended", page)
        self.assertIn('<html lang="en">', page)
        self.assertIn("分享已結束", self.get("/s/missing", "zh-TW")[2])


if __name__ == "__main__":
    unittest.main()
