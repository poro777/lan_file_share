"""Verify the shared text conversation over real HTTP connections."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import tempfile
import threading
import unittest
from urllib.parse import urlencode

import app


class TextIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="lan-text-tests-")
        self.server = app.ShareServer(("127.0.0.1", 0), self.temp.name,
                                      ["192.168.1.42", "192.168.2.42"], self.temp.name)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def send(self, data, host="192.168.1.42"):
        return self.request("POST", "/api/text", json.dumps(data, ensure_ascii=False).encode("utf-8"),
                            {"Content-Type": "application/json", "X-Text-Token": self.server.text_token,
                             "Host": host, "Origin": "http://" + host})

    def history(self, **query):
        status, _, body = self.request("GET", "/api/text?" + urlencode(query))
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def test_lan_pages_link_to_same_conversation_without_admin_credentials(self):
        status, headers, page = self.request("GET", "/text", headers={"Host": "192.168.1.42"})
        self.assertEqual(status, 200)
        self.assertIn(self.server.text_token.encode(), page)
        self.assertNotIn(self.server.admin_token.encode(), page)
        self.assertNotIn(self.server.upload_token.encode(), page)
        self.assertIn(b'href="/downloads"', page)
        self.assertIn(b'id="text-input"', page)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        for route in ("/downloads", "/s/missing"):
            self.assertIn(b'href="/text"', self.request("GET", route)[2])
        self.assertEqual(self.request("GET", "/text.js")[0], 200)
        self.assertNotIn(b"__TEXT_", page)
        page = self.request("GET", "/text?host=192.168.2.42")[2]
        self.assertIn(f'http://192.168.2.42:{self.server.server_port}/text'.encode(), page)

    def test_host_home_embeds_shared_conversation_and_keeps_management_local(self):
        status, _, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.server.text_token.encode(), page)
        self.assertIn(self.server.admin_token.encode(), page)
        self.assertIn(b'role="tablist"', page)
        self.assertIn(b'id="tab-files" type="button" role="tab" aria-selected="true" aria-controls="file-transfer"', page)
        self.assertIn(b'id="tab-text" type="button" role="tab" aria-selected="false" aria-controls="text-transfer"', page)
        self.assertIn(b'id="file-transfer" role="tabpanel"', page)
        self.assertIn(b'id="text-transfer" class="host-text-transfer" role="tabpanel" aria-labelledby="tab-text" tabindex="0" hidden', page)
        self.assertIn(b'src="/text.js" type="module"', page)
        self.assertIn(b'id="file-input"', page)
        self.assertEqual(page.count(b'id="text-input"'), 1)
        self.assertEqual(page.count(b'id="conversation"'), 1)
        self.assertNotIn(b"__TEXT_", page)
        self.assertEqual(self.request("GET", "/", headers={"Host": "192.168.1.42"})[0], 403)

    def test_two_platforms_share_unicode_multiline_and_incremental_history(self):
        payload = {"text": "第一行\nhttps://example.com/?a=1&b=2\n<script>alert('x')</script> 😀", "sender": "手機"}
        status, _, body = self.send(payload)
        self.assertEqual(status, 201, body)
        first = json.loads(body)
        self.assertEqual(first["text"], payload["text"])
        initial = self.history()
        self.assertEqual(initial["messages"], [first])
        status, _, body = self.send({"text": "Mac 收到了", "sender": "Mac"}, "192.168.2.42")
        self.assertEqual(status, 201, body)
        update = self.history(after=first["id"], session=initial["session"])
        self.assertEqual(update["messages"], [json.loads(body)])
        self.assertEqual(update["latest_id"], first["id"] + 1)
        self.assertEqual(self.history(after=update["latest_id"], session=update["session"])["messages"], [])
        self.assertEqual(len(self.history()["messages"]), 2)

    def test_writes_require_text_token_and_same_origin(self):
        body = b'{"text":"blocked"}'
        base = {"Content-Type": "application/json", "Host": "192.168.1.42"}
        for extra in ({}, {"X-Text-Token": self.server.admin_token},
                      {"X-Text-Token": self.server.text_token, "Origin": "http://other.example"}):
            self.assertEqual(self.request("POST", "/api/text", body, {**base, **extra})[0], 403)
        self.assertEqual(self.history()["messages"], [])
        self.assertEqual(self.send({"text": "allowed"})[0], 201)
        self.assertEqual(self.request("GET", "/api/files", headers={"Host": "192.168.1.42", "X-Admin-Token": self.server.text_token})[0], 403)

    def test_invalid_and_oversized_messages_do_not_enter_history(self):
        for data in (None, [], {"text": " \n\t"}, {"text": 12}, {"text": "x" * (app.TEXT_LIMIT + 1)},
                     {"text": "hello", "sender": []}, {"text": "hello", "sender": "x" * 41},
                     {"text": "hello", "sender": "name\n"}):
            self.assertEqual(self.send(data)[0], 400, repr(data)[:100])
        headers = {"Content-Type": "application/json", "X-Text-Token": self.server.text_token}
        for body in (b"{", b'{"text":"\\ud800"}', b"x" * (128 * 1024 + 1)):
            self.assertEqual(self.request("POST", "/api/text", body, headers)[0], 400)
        self.assertEqual(self.history()["messages"], [])
        self.assertEqual(self.send({"text": "文" * app.TEXT_LIMIT})[0], 201)
        self.assertEqual(self.send({"text": "ok", "sender": "  "})[0], 201)
        self.assertEqual(self.history()["messages"][-1]["sender"], "訪客")
        self.assertEqual(self.request("GET", "/api/text?after=-1")[0], 400)
        self.assertEqual(self.request("GET", "/api/text?after=nope")[0], 400)

    def test_history_retention_and_session_reset(self):
        for number in range(app.TEXT_HISTORY_LIMIT + 3):
            self.assertEqual(self.send({"text": str(number)})[0], 201)
        history = self.history()
        self.assertEqual(len(history["messages"]), app.TEXT_HISTORY_LIMIT)
        self.assertEqual(history["oldest_id"], 4)
        self.assertEqual(history["messages"][0]["text"], "3")
        self.assertEqual(self.history(after=100, session="previous-server")["messages"], history["messages"])
        self.assertEqual(self.history(after=999999, session=history["session"])["messages"], history["messages"])
        restarted = app.ShareServer(("127.0.0.1", 0), self.temp.name, [], self.temp.name)
        try:
            self.assertEqual(restarted.messages, [])
            self.assertNotEqual(restarted.text_session, self.server.text_session)
            self.assertNotEqual(restarted.text_token, self.server.text_token)
        finally:
            restarted.server_close()

    def test_concurrent_devices_keep_all_messages_in_order(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda number: self.send({"text": str(number), "sender": "裝置"}), range(24)))
        self.assertTrue(all(result[0] == 201 for result in results))
        messages = self.history()["messages"]
        self.assertEqual([item["id"] for item in messages], list(range(1, 25)))
        self.assertEqual({item["text"] for item in messages}, {str(number) for number in range(24)})


if __name__ == "__main__":
    unittest.main()
