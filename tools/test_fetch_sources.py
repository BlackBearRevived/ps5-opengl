# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulated Mesa fetches. These tests never use the network."""
import hashlib
import importlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

FETCH = importlib.import_module("fetch-sources")
PIN = {"url": "https://example.invalid/mesa", "sha256": hashlib.sha256(b"valid").hexdigest()}


def response(content):
    body = io.BytesIO(content)
    body.headers = {"Content-Length": "5"}
    return body


def http_error(code):
    return urllib.error.HTTPError(PIN["url"], code, "test", {}, io.BytesIO())


class MesaFetchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive = Path(tmp.name) / "mesa.tar.xz"

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_restarts_from_zero_and_checks_integrity(self, fetch, sleep):
        fetch.side_effect = [urllib.error.URLError(TimeoutError()), response(b"val"), response(b"valid")]
        FETCH.download_mesa(PIN, self.archive)
        self.assertEqual(self.archive.read_bytes(), b"valid")
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 5])
        self.assertEqual(list(self.archive.parent.iterdir()), [self.archive])
        fetch.assert_called_with(PIN["url"], timeout=45)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_transient_errors_are_bounded(self, fetch, sleep):
        fetch.side_effect = [http_error(503), ConnectionResetError(), TimeoutError()]
        with self.assertRaises(TimeoutError):
            FETCH.download_mesa(PIN, self.archive)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(list(self.archive.parent.iterdir()), [])

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_no_retries_on_permanent_error_or_bad_digest(self, fetch, sleep):
        for result, error in [(http_error(404), urllib.error.HTTPError),
                              (PermissionError(), PermissionError), (response(b"wrong"), ValueError)]:
            with self.subTest(result=result):
                fetch.side_effect = [result]
                with self.assertRaises(error):
                    FETCH.download_mesa(PIN, self.archive)
                self.assertEqual(list(self.archive.parent.iterdir()), [])
        sleep.assert_not_called()
