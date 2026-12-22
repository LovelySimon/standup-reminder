"""运行日志轮转、体积上限保护与定时过期清理单元测试。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from logger import LOG_FILE_NAME, LogManager, format_bytes


class TestLogManager(unittest.TestCase):
    def test_rollover_and_total_size_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_dir = Path(td) / "logs"
            # 单文件 64KB，总空间上限 128KB
            mgr = LogManager(
                log_dir=log_dir,
                max_file_bytes=64 * 1024,
                max_total_bytes=128 * 1024,
                max_age_days=7,
                cleanup_interval_seconds=60,
            )
            log = mgr.setup(also_console=False)
            try:
                payload = "A" * 1024
                # 连续写入约 300KB，必然触发多次轮转与自动空间裁剪
                for i in range(300):
                    log.info("line-%04d %s", i, payload)

                mgr.cleanup_logs(force=True)
                total = mgr.get_total_size_bytes()
                self.assertGreater(total, 0)
                self.assertLessEqual(total, 128 * 1024)
                self.assertTrue((log_dir / LOG_FILE_NAME).exists())
            finally:
                mgr.close()

    def test_expired_archives_cleaned_by_age_and_interval(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_dir = Path(td) / "logs"
            mgr = LogManager(
                log_dir=log_dir,
                max_file_bytes=64 * 1024,
                max_total_bytes=5 * 1024 * 1024,
                max_age_days=7,
                cleanup_interval_seconds=300,
            )
            mgr.setup(also_console=False)
            try:
                old_file = log_dir / f"{LOG_FILE_NAME}.1"
                fresh_file = log_dir / f"{LOG_FILE_NAME}.2"
                old_file.write_text("old log content", encoding="utf-8")
                fresh_file.write_text("fresh log content", encoding="utf-8")

                now = time.time()
                # old_file 设为 10 天前，fresh_file 设为 1 天前
                os.utime(old_file, (now - 10 * 86400, now - 10 * 86400))
                os.utime(fresh_file, (now - 1 * 86400, now - 1 * 86400))

                # 刚刚 setup 时已清理过一次，间隔未到时不重复扫描
                removed_early = mgr.cleanup_logs(force=False, now_ts=now + 60)
                self.assertEqual(removed_early, 0)
                self.assertTrue(old_file.exists())

                # 超过 300 秒定时周期后自动清理过期文件，保留未过期文件
                removed = mgr.cleanup_logs(force=False, now_ts=now + 400)
                self.assertEqual(removed, 1)
                self.assertFalse(old_file.exists())
                self.assertTrue(fresh_file.exists())
            finally:
                mgr.close()

    def test_oversized_archive_directory_pruned_oldest_first(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_dir = Path(td) / "logs"
            mgr = LogManager(
                log_dir=log_dir,
                max_file_bytes=64 * 1024,
                max_total_bytes=100 * 1024,
                max_age_days=7,
            )
            mgr.setup(also_console=False)
            try:
                now = time.time()
                f_oldest = log_dir / f"{LOG_FILE_NAME}.3"
                f_mid = log_dir / f"{LOG_FILE_NAME}.2"
                f_newest = log_dir / f"{LOG_FILE_NAME}.1"

                for fp, age in ((f_oldest, 300), (f_mid, 200), (f_newest, 100)):
                    fp.write_bytes(b"X" * (60 * 1024))
                    os.utime(fp, (now - age, now - age))

                removed = mgr.cleanup_logs(force=True, now_ts=now)
                self.assertGreaterEqual(removed, 2)
                self.assertFalse(f_oldest.exists())
                self.assertFalse(f_mid.exists())
                self.assertTrue(f_newest.exists())
                self.assertLessEqual(mgr.get_total_size_bytes(), 100 * 1024)
            finally:
                mgr.close()

    def test_format_bytes(self) -> None:
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(2048), "2.0 KB")
        self.assertEqual(format_bytes(2 * 1024 * 1024), "2.00 MB")


if __name__ == "__main__":
    unittest.main()
