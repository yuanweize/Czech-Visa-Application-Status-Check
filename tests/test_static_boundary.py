"""Loopback-only regression tests with synthetic storage."""
import http.client
import tempfile
import threading
import unittest
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from monitor.server.api_handler import APIHandler
from monitor.server.http_server import start_http_server


class StaticBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.site = self.root / 'site'
        (self.site / 'assets').mkdir(parents=True)
        for f in ('index.html', 'assets/app.js', 'assets/style.css', 'assets/logo.png'):
            (self.site / f).write_bytes(b'public')
        (self.site / 'private.json').write_bytes(b'fixture-private')
        (self.root / 'outside.json').write_bytes(b'fixture-private')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), partial(APIHandler, site_dir=str(self.site)))
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.temp.cleanup()

    def fetch(self, path, headers=None):
        with_connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        try:
            with_connection.request('GET', path, headers=headers or {})
            response = with_connection.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            with_connection.close()

    def test_public_assets(self):
        for path in ('/', '/index.html', '/assets/app.js', '/assets/style.css', '/assets/logo.png'):
            with self.subTest(path=path):
                self.assertEqual(self.fetch(path)[:2], (200, b'public'))

    def test_private_paths(self):
        for path in ('/private.json', '/assets/../private.json', '/assets/../../outside.json', '/config/users.json', '/assets/../config/users.json', '/assets/%2e%2e/config/users.json'):
            with self.subTest(path=path):
                status, body, _ = self.fetch(path)
                self.assertNotEqual(status, 200)
                self.assertNotIn(b'fixture-private', body)

    def test_symlink(self):
        (self.site / 'assets/app.js').unlink()
        (self.site / 'assets/app.js').symlink_to(self.root / 'outside.json')
        status, body, _ = self.fetch('/assets/app.js')
        self.assertNotEqual(status, 200)
        self.assertNotIn(b'fixture-private', body)

    def test_cache(self):
        status, _, headers = self.fetch('/assets/app.js')
        self.assertEqual(status, 200)
        self.assertEqual(self.fetch('/assets/app.js', {'If-None-Match': headers['ETag']})[0], 304)

    def test_fallback_is_closed(self):
        with patch('monitor.server.http_server.API_AVAILABLE', False), patch('monitor.server.http_server.ThreadingHTTPServer') as server:
            start_http_server(str(self.site), 0, threading.Event(), lambda _: None)
            server.assert_not_called()


if __name__ == '__main__':
    unittest.main()
