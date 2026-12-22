"""运行日志管理模块：
1. 记录启动/退出、状态切换、视频识别、提醒/倒计时事件及所有未捕获异常（含 Tkinter 与后台线程）。
2. 自动按单文件大小轮转，并限制日志目录最大总占用空间与最长保留天数，支持启动与定时清理。
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

LOG_FILE_NAME = "standup.log"
LOGGER_NAME = "standup_reminder"


class BoundedRotatingFileHandler(RotatingFileHandler):
    """在标准大小轮转的基础上，轮转后自动触发目录级总空间清理。"""

    def __init__(
        self,
        filename: str | Path,
        max_bytes: int,
        backup_count: int,
        on_rollover: Callable[[], None] | None = None,
    ) -> None:
        self._on_rollover = on_rollover
        super().__init__(
            filename=str(filename),
            mode="a",
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
            delay=False,
        )

    def doRollover(self) -> None:
        super().doRollover()
        if self._on_rollover:
            try:
                self._on_rollover()
            except Exception:
                pass


class LogManager:
    """统一管理日志目录、大小上限、过期清理与全局异常钩子。"""

    def __init__(
        self,
        log_dir: Path,
        max_file_bytes: int = 1 * 1024 * 1024,
        max_total_bytes: int = 5 * 1024 * 1024,
        max_age_days: int = 7,
        cleanup_interval_seconds: int = 1800,
    ) -> None:
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = self.log_dir / LOG_FILE_NAME

        self.max_file_bytes = max(64 * 1024, int(max_file_bytes))
        self.max_total_bytes = max(self.max_file_bytes, int(max_total_bytes))
        self.max_age_days = max(1, int(max_age_days))
        self.cleanup_interval_seconds = max(60, int(cleanup_interval_seconds))

        self._lock = threading.Lock()
        self._handler: BoundedRotatingFileHandler | None = None
        self._last_cleanup_ts: float = 0.0
        self.logger = logging.getLogger(LOGGER_NAME)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False

    def setup(self, also_console: bool = False) -> logging.Logger:
        """初始化文件日志处理器并执行一次启动清理。"""
        with self._lock:
            self._close_existing_handlers()

            backup_count = max(1, (self.max_total_bytes // self.max_file_bytes))
            fmt = logging.Formatter(
                fmt="%(asctime)s [%(levelname)s] [%(threadName)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )

            file_handler = BoundedRotatingFileHandler(
                filename=self.log_file,
                max_bytes=self.max_file_bytes,
                backup_count=backup_count,
                on_rollover=self.cleanup_logs,
            )
            file_handler.setFormatter(fmt)
            self.logger.addHandler(file_handler)
            self._handler = file_handler

            if also_console:
                stream_handler = logging.StreamHandler(sys.stdout)
                stream_handler.setFormatter(fmt)
                self.logger.addHandler(stream_handler)

        self.cleanup_logs(force=True)
        return self.logger

    def _close_existing_handlers(self) -> None:
        for h in list(self.logger.handlers):
            self.logger.removeHandler(h)
            try:
                h.flush()
                h.close()
            except Exception:
                pass
        self._handler = None

    def close(self) -> None:
        with self._lock:
            self._close_existing_handlers()

    def update_limits(
        self,
        max_total_mb: int,
        max_age_days: int,
    ) -> None:
        """运行时动态更新日志保留策略并立刻执行一次检查清理。"""
        new_total = max(1, min(100, int(max_total_mb))) * 1024 * 1024
        new_days = max(1, min(90, int(max_age_days)))
        self.max_total_bytes = max(self.max_file_bytes, new_total)
        self.max_age_days = new_days
        if self._handler:
            self._handler.backupCount = max(1, self.max_total_bytes // self.max_file_bytes)
        self.cleanup_logs(force=True)

    def _iter_log_files(self) -> list[Path]:
        if not self.log_dir.exists():
            return []
        files = [
            p
            for p in self.log_dir.iterdir()
            if p.is_file() and (p.name == LOG_FILE_NAME or p.name.startswith(f"{LOG_FILE_NAME}."))
        ]
        # 最旧的排前面，便于优先清理
        files.sort(key=lambda p: p.stat().st_mtime)
        return files

    def get_total_size_bytes(self) -> int:
        total = 0
        for p in self._iter_log_files():
            try:
                total += p.stat().st_size
            except OSError:
                pass
        return total

    def cleanup_logs(self, force: bool = False, now_ts: float | None = None) -> int:
        """按时间与体积上限清理旧日志，返回本次删除/释放的文件数。"""
        now = time.time() if now_ts is None else now_ts
        if not force and (now - self._last_cleanup_ts) < self.cleanup_interval_seconds:
            return 0

        removed = 0
        with self._lock:
            self._last_cleanup_ts = now
            cutoff_ts = now - self.max_age_days * 86400
            active_resolved = self.log_file.resolve()

            # 1. 删除超过保留天数的历史归档日志
            for p in self._iter_log_files():
                if p.resolve() == active_resolved:
                    continue
                try:
                    if p.stat().st_mtime < cutoff_ts:
                        p.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    pass

            # 2. 若总占用空间超过上限，从最旧的归档日志开始逐个删除
            files = self._iter_log_files()
            total_bytes = sum(self._safe_size(p) for p in files)
            for p in files:
                if total_bytes <= self.max_total_bytes:
                    break
                if p.resolve() == active_resolved:
                    continue
                sz = self._safe_size(p)
                try:
                    p.unlink(missing_ok=True)
                    total_bytes -= sz
                    removed += 1
                except OSError:
                    pass

            # 3. 极端兜底：如果仅剩活跃文件本身仍超过总上限，清空重开以守住磁盘红线
            if total_bytes > self.max_total_bytes and self.log_file.exists():
                try:
                    if self._handler and self._handler.stream:
                        self._handler.stream.flush()
                        self._handler.stream.seek(0)
                        self._handler.stream.truncate(0)
                    else:
                        self.log_file.write_text("", encoding="utf-8")
                    removed += 1
                except OSError:
                    pass

        return removed

    @staticmethod
    def _safe_size(p: Path) -> int:
        try:
            return p.stat().st_size
        except OSError:
            return 0

    def install_exception_hooks(self, tk_root=None) -> None:
        """接管主线程、后台线程与 Tkinter 回调中的未捕获异常，防止静默崩溃。"""
        log = self.logger

        def _sys_hook(exc_type, exc_value, exc_tb) -> None:
            if issubclass(exc_type, KeyboardInterrupt):
                sys.__excepthook__(exc_type, exc_value, exc_tb)
                return
            log.critical("未捕获的主线程异常", exc_info=(exc_type, exc_value, exc_tb))

        def _thread_hook(args: threading.ExceptHookArgs) -> None:
            log.error(
                "未捕获的后台线程异常 (thread=%s)",
                args.thread.name if args.thread else "unknown",
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )

        sys.excepthook = _sys_hook
        threading.excepthook = _thread_hook

        if tk_root is not None:
            def _tk_hook(exc_type, exc_value, exc_tb) -> None:
                log.error("未捕获的界面回调异常", exc_info=(exc_type, exc_value, exc_tb))

            tk_root.report_callback_exception = _tk_hook


def get_logger(subname: str | None = None) -> logging.Logger:
    if subname:
        return logging.getLogger(f"{LOGGER_NAME}.{subname}")
    return logging.getLogger(LOGGER_NAME)


def format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"
