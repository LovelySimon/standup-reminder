"""版本号比较、GitHub Release 解析与安装包下载/SHA-256 校验单元测试。"""

from __future__ import annotations

import hashlib
import http.server
import socketserver
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from updater import (
    ReleaseInfo,
    _open_url,
    _reset_direct_preference,
    download_installer,
    is_newer_version,
    parse_release_payload,
    parse_version,
    verify_sha256,
)
from version import APP_VERSION


class _FakeResponse:
    def __init__(self, body: bytes = b"ok") -> None:
        self._body = body
        self.status = 200
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            return self._body
        return self._body[:size]

    def geturl(self) -> str:
        return "https://example.com/"


class TestUpdater(unittest.TestCase):
    def setUp(self) -> None:
        _reset_direct_preference()

    def tearDown(self) -> None:
        _reset_direct_preference()

    def test_urlopen_falls_back_to_direct_when_proxy_tls_fails(self) -> None:
        import urllib.request

        direct = mock.MagicMock()
        direct.open.return_value = _FakeResponse(b"direct-ok")
        req = urllib.request.Request("https://example.com/releases/latest")
        with mock.patch("updater._has_configured_proxy", return_value=True), mock.patch(
            "updater.urllib.request.urlopen",
            side_effect=urllib.error.URLError("SSL: UNEXPECTED_EOF_WHILE_READING"),
        ), mock.patch("updater._direct_opener", direct):
            with _open_url(req, timeout=3.0) as resp:
                self.assertEqual(resp.read(), b"direct-ok")
            self.assertEqual(direct.open.call_count, 1)
            self.assertEqual(direct.open.call_args.kwargs["timeout"], 3.0)

    def test_urlopen_prefers_direct_after_proxy_fallback_succeeded(self) -> None:
        import urllib.request

        direct = mock.MagicMock()
        direct.open.return_value = _FakeResponse(b"direct-ok")
        req = urllib.request.Request("https://example.com/expanded_assets")
        with mock.patch("updater._has_configured_proxy", return_value=True), mock.patch(
            "updater.urllib.request.urlopen",
            side_effect=urllib.error.URLError("proxy TLS closed"),
        ) as via_proxy, mock.patch("updater._direct_opener", direct):
            with _open_url(req, timeout=3.0):
                pass
            with _open_url(req, timeout=3.0):
                pass
            self.assertEqual(via_proxy.call_count, 1)
            self.assertEqual(direct.open.call_count, 2)

    def test_urlopen_tries_direct_when_proxy_is_rate_limited(self) -> None:
        import urllib.error
        import urllib.request

        direct = mock.MagicMock()
        direct.open.return_value = _FakeResponse(b"direct-ok")
        req = urllib.request.Request("https://api.github.com/repos/LovelySimon/standup-reminder/releases/latest")
        rate_limited = urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded", {}, None)
        with mock.patch("updater._has_configured_proxy", return_value=True), mock.patch(
            "updater.urllib.request.urlopen", side_effect=rate_limited
        ), mock.patch("updater._direct_opener", direct):
            with _open_url(req, timeout=3.0) as resp:
                self.assertEqual(resp.read(), b"direct-ok")
            direct.open.assert_called_once()

    def test_urlopen_keeps_original_error_when_direct_also_fails(self) -> None:
        import urllib.error
        import urllib.request

        direct = mock.MagicMock()
        direct.open.side_effect = urllib.error.URLError("direct also failed")
        req = urllib.request.Request("https://example.com/")
        original = urllib.error.URLError("proxy TLS closed")
        with mock.patch("updater._has_configured_proxy", return_value=True), mock.patch(
            "updater.urllib.request.urlopen", side_effect=original
        ), mock.patch("updater._direct_opener", direct):
            with self.assertRaises(urllib.error.URLError) as ctx:
                _open_url(req, timeout=1.0)
            self.assertIs(ctx.exception, original)

    def test_urlopen_without_proxy_does_not_retry_direct(self) -> None:
        import urllib.error
        import urllib.request

        direct = mock.MagicMock()
        req = urllib.request.Request("https://example.com/")
        with mock.patch("updater._has_configured_proxy", return_value=False), mock.patch(
            "updater.urllib.request.urlopen", side_effect=urllib.error.URLError("offline")
        ), mock.patch("updater._direct_opener", direct):
            with self.assertRaises(urllib.error.URLError):
                _open_url(req, timeout=1.0)
            direct.open.assert_not_called()

    def test_version_parsing_and_comparison(self) -> None:
        self.assertEqual(parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(parse_version("1.10.0-rc1"), (1, 10, 0))
        self.assertTrue(is_newer_version("v1.1.0", "1.0.0"))
        self.assertTrue(is_newer_version("1.0.1", "1.0.0"))
        self.assertTrue(is_newer_version("2.0", "1.9.9"))
        self.assertFalse(is_newer_version("v1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("0.9.9", "1.0.0"))
        self.assertGreaterEqual(len(parse_version(APP_VERSION)), 3)

    def test_parse_release_payload_prefers_setup_exe_and_digest(self) -> None:
        digest_hex = "a" * 64
        payload = {
            "tag_name": "v1.2.0",
            "name": "久坐提醒助手 v1.2.0",
            "html_url": "https://github.com/LovelySimon/standup-reminder/releases/tag/v1.2.0",
            "body": "更新日志",
            "assets": [
                {
                    "name": "portable.exe",
                    "browser_download_url": "https://example.com/portable.exe",
                    "size": 1000,
                },
                {
                    "name": "StandUpReminder_Setup_v1.2.0.exe",
                    "browser_download_url": "https://example.com/StandUpReminder_Setup_v1.2.0.exe",
                    "size": 14500000,
                    "digest": f"sha256:{digest_hex}",
                },
            ],
        }
        rel = parse_release_payload(payload)
        self.assertEqual(rel.version, "1.2.0")
        self.assertEqual(rel.asset_name, "StandUpReminder_Setup_v1.2.0.exe")
        self.assertEqual(rel.expected_sha256, digest_hex)
        self.assertEqual(rel.asset_size, 14500000)

    def test_parse_release_payload_falls_back_to_body_sha256(self) -> None:
        body_hash = "0123456789abcdef" * 4
        payload = {
            "tag_name": "v1.2.1",
            "body": f"- SHA-256：`{body_hash}`",
            "assets": [
                {
                    "name": "StandUpReminder_Setup_v1.2.1.exe",
                    "browser_download_url": "https://example.com/setup.exe",
                    "size": 123,
                }
            ],
        }
        rel = parse_release_payload(payload)
        self.assertEqual(rel.expected_sha256, body_hash)

    def test_download_installer_and_sha256_verification(self) -> None:
        sample_bytes = b"MZ-FAKE-SETUP-BINARY-" * 2048
        good_hash = hashlib.sha256(sample_bytes).hexdigest()

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(sample_bytes)))
                self.end_headers()
                self.wfile.write(sample_bytes)

            def log_message(self, format, *args):
                pass

        with socketserver.TCPServer(("127.0.0.1", 0), _Handler) as httpd:
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                with tempfile.TemporaryDirectory() as td:
                    progress_events: list[tuple[int, int]] = []
                    rel_ok = ReleaseInfo(
                        version="1.2.0",
                        tag_name="v1.2.0",
                        title="v1.2.0",
                        notes="",
                        html_url="https://example.com",
                        asset_name="StandUpReminder_Setup_v1.2.0.exe",
                        download_url=f"http://127.0.0.1:{port}/setup.exe",
                        asset_size=len(sample_bytes),
                        expected_sha256=good_hash,
                    )
                    out = download_installer(
                        rel_ok,
                        on_progress=lambda d, tot: progress_events.append((d, tot)),
                        dest_dir=Path(td),
                    )
                    self.assertTrue(out.exists())
                    self.assertTrue(verify_sha256(out, good_hash))
                    self.assertEqual(progress_events[-1][0], len(sample_bytes))

                    # 校验不匹配时必须拒绝并清理临时文件
                    rel_bad = ReleaseInfo(
                        version="1.2.0",
                        tag_name="v1.2.0",
                        title="v1.2.0",
                        notes="",
                        html_url="https://example.com",
                        asset_name="bad_setup.exe",
                        download_url=f"http://127.0.0.1:{port}/setup.exe",
                        asset_size=len(sample_bytes),
                        expected_sha256="f" * 64,
                    )
                    with self.assertRaises(ValueError):
                        download_installer(rel_bad, dest_dir=Path(td))
                    self.assertFalse((Path(td) / "bad_setup.exe").exists())
                    self.assertFalse((Path(td) / "bad_setup.exe.part").exists())
            finally:
                httpd.shutdown()

    def test_web_redirect_check_bypasses_api_403(self) -> None:
        from updater import check_for_update

        sha_hex = "ab" * 32

        class _RedirectHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/releases/latest":
                    self.send_response(302)
                    self.send_header("Location", "/releases/tag/v1.9.0")
                    self.end_headers()
                elif self.path == "/releases/tag/v1.9.0":
                    body = f"<html><body>SHA-256: <code>{sha_hex}</code></body></html>".encode("utf-8")
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(403)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        with socketserver.TCPServer(("127.0.0.1", 0), _RedirectHandler) as httpd:
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                res = check_for_update(
                    current_version="1.1.0",
                    api_url=f"http://127.0.0.1:{port}/api_403",
                    releases_page_url=f"http://127.0.0.1:{port}/releases/latest",
                    timeout=5.0,
                )
                self.assertTrue(res.ok)
                self.assertTrue(res.has_update)
                self.assertIsNotNone(res.release)
                self.assertEqual(res.release.version, "1.9.0")
                self.assertEqual(res.release.expected_sha256, sha_hex)
                self.assertTrue(res.release.download_url.endswith("StandUpReminder_Setup_v1.9.0.exe"))
            finally:
                httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
