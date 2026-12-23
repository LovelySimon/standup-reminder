"""版本号比较、GitHub Release 解析与安装包下载/SHA-256 校验单元测试。"""

from __future__ import annotations

import hashlib
import http.server
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from updater import (
    ReleaseInfo,
    download_installer,
    is_newer_version,
    parse_release_payload,
    parse_version,
    verify_sha256,
)
from version import APP_VERSION


class TestUpdater(unittest.TestCase):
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
        rel = parse_release_payload(payload, platform_key="windows")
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
        rel = parse_release_payload(payload, platform_key="windows")
        self.assertEqual(rel.expected_sha256, body_hash)

    def test_parse_release_payload_selects_macos_dmg_before_zip(self) -> None:
        digest_hex = "b" * 64
        payload = {
            "tag_name": "v1.2.0",
            "html_url": "https://example.com/release",
            "assets": [
                {
                    "name": "StandUpReminder_Setup_v1.2.0.exe",
                    "browser_download_url": "https://example.com/setup.exe",
                    "size": 100,
                },
                {
                    "name": "StandUpReminder-v1.2.0-macOS-arm64.zip",
                    "browser_download_url": "https://example.com/app.zip",
                    "size": 200,
                },
                {
                    "name": "StandUpReminder-v1.2.0-macOS-arm64.dmg",
                    "browser_download_url": "https://example.com/app.dmg",
                    "size": 300,
                    "digest": f"sha256:{digest_hex}",
                },
            ],
        }
        rel = parse_release_payload(payload, platform_key="macos", arch="arm64")
        self.assertEqual(rel.asset_name, "StandUpReminder-v1.2.0-macOS-arm64.dmg")
        self.assertEqual(rel.download_url, "https://example.com/app.dmg")
        self.assertEqual(rel.asset_size, 300)
        self.assertEqual(rel.expected_sha256, digest_hex)

    def test_parse_release_payload_returns_empty_when_platform_asset_missing(self) -> None:
        payload = {
            "tag_name": "v1.2.0",
            "html_url": "https://example.com/release",
            "assets": [
                {
                    "name": "StandUpReminder_Setup_v1.2.0.exe",
                    "browser_download_url": "https://example.com/setup.exe",
                    "size": 100,
                }
            ],
        }
        rel = parse_release_payload(payload, platform_key="macos")
        self.assertEqual(rel.asset_name, "")
        self.assertEqual(rel.download_url, "")

    def test_parse_release_payload_pairs_body_sha256_with_selected_asset(self) -> None:
        windows_hash = "1" * 64
        macos_hash = "2" * 64
        payload = {
            "tag_name": "v1.2.0",
            "html_url": "https://example.com/release",
            "body": (
                "- StandUpReminder_Setup_v1.2.0.exe\n"
                f"  SHA-256: {windows_hash}\n"
                "- StandUpReminder-v1.2.0-macOS-arm64.dmg\n"
                f"  SHA-256: {macos_hash}\n"
            ),
            "assets": [
                {
                    "name": "StandUpReminder_Setup_v1.2.0.exe",
                    "browser_download_url": "https://example.com/setup.exe",
                    "size": 100,
                },
                {
                    "name": "StandUpReminder-v1.2.0-macOS-arm64.dmg",
                    "browser_download_url": "https://example.com/StandUpReminder-v1.2.0-macOS-arm64.dmg",
                    "size": 200,
                },
            ],
        }
        win_rel = parse_release_payload(payload, platform_key="windows")
        mac_rel = parse_release_payload(payload, platform_key="macos", arch="arm64")
        self.assertEqual(win_rel.expected_sha256, windows_hash)
        self.assertEqual(mac_rel.expected_sha256, macos_hash)

        payload["body"] = f"SHA-256: {windows_hash}\nSHA-256: {macos_hash}\n"
        ambiguous = parse_release_payload(payload, platform_key="macos", arch="arm64")
        self.assertEqual(ambiguous.expected_sha256, "")

        # 目标文件名单独一行、下一行是另一个安装包及其哈希时，不能误用对方的哈希
        payload["body"] = (
            "StandUpReminder-v1.2.0-macOS-arm64.dmg\n"
            f"StandUpReminder_Setup_v1.2.0.exe  SHA-256: {windows_hash}\n"
            f"- StandUpReminder-v1.2.0-macOS-arm64.zip  SHA-256: {macos_hash}\n"
        )
        mismatched_neighbor = parse_release_payload(payload, platform_key="macos", arch="arm64")
        self.assertEqual(mismatched_neighbor.expected_sha256, "")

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
                    platform_key="windows",
                )
                self.assertTrue(res.ok)
                self.assertTrue(res.has_update)
                self.assertIsNotNone(res.release)
                self.assertEqual(res.release.version, "1.9.0")
                self.assertEqual(res.release.expected_sha256, sha_hex)
                self.assertTrue(res.release.download_url.endswith("StandUpReminder_Setup_v1.9.0.exe"))
            finally:
                httpd.shutdown()

    def test_web_redirect_selects_macos_asset_and_matching_hash(self) -> None:
        from unittest import mock

        import updater

        windows_hash = "1" * 64
        macos_hash = "2" * 64
        final_url = "https://github.com/LovelySimon/standup-reminder/releases/tag/v1.9.0"
        page_html = (
            f"StandUpReminder_Setup_v1.9.0.exe SHA-256: {windows_hash}\n"
            f"StandUpReminder-v1.9.0-macOS-arm64.dmg SHA-256: {macos_hash}\n"
        ).encode("utf-8")
        assets_html = (
            '<a href="/LovelySimon/standup-reminder/releases/download/v1.9.0/'
            'StandUpReminder_Setup_v1.9.0.exe">exe</a>'
            '<a href="/LovelySimon/standup-reminder/releases/download/v1.9.0/'
            'StandUpReminder-v1.9.0-macOS-arm64.dmg">dmg</a>'
        ).encode("utf-8")

        class _Response:
            def __init__(self, body: bytes) -> None:
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self) -> bytes:
                return self._body

            def geturl(self) -> str:
                return final_url

        def fake_urlopen(req, timeout=None):
            url = getattr(req, "full_url", str(req))
            if "expanded_assets" in url:
                return _Response(assets_html)
            if url.endswith("/releases/latest"):
                return _Response(page_html)
            raise AssertionError(f"unexpected URL: {url}")

        with mock.patch.object(updater.urllib.request, "urlopen", side_effect=fake_urlopen):
            res = updater.check_for_update(
                current_version="1.2.0",
                api_url="http://127.0.0.1:1/api",
                releases_page_url="https://github.com/LovelySimon/standup-reminder/releases/latest",
                platform_key="macos",
                arch="arm64",
            )
        self.assertTrue(res.ok)
        self.assertTrue(res.has_update)
        self.assertIsNotNone(res.release)
        self.assertEqual(res.release.asset_name, "StandUpReminder-v1.9.0-macOS-arm64.dmg")
        self.assertEqual(
            res.release.download_url,
            "https://github.com/LovelySimon/standup-reminder/releases/download/v1.9.0/"
            "StandUpReminder-v1.9.0-macOS-arm64.dmg",
        )
        self.assertEqual(res.release.expected_sha256, macos_hash)


if __name__ == "__main__":
    unittest.main()
