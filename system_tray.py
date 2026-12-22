"""按运行平台导出系统托盘/菜单栏实现，并在 macOS 缺少 PyObjC 时优雅降级。"""

from __future__ import annotations

import sys

from logger import get_logger

log = get_logger("tray")


class _NoopTray:
    """无托盘环境下保持最小窗口可用，避免主流程崩溃。"""

    def __init__(self, *args, **kwargs) -> None:
        self.is_active = False

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def update_tooltip(self, text: str) -> None:
        return None

    def show_balloon(self, title: str, message: str) -> None:
        return None


if sys.platform == "win32":
    from tray import SystemTrayIcon  # noqa: F401
elif sys.platform == "darwin":
    try:
        from mac_tray import SystemTrayIcon  # noqa: F401
    except Exception as exc:  # pragma: no cover - 依赖缺失的降级路径
        log.warning("macOS 菜单栏图标不可用（请安装 pyobjc-framework-Cocoa）: %s", exc)

        class SystemTrayIcon(_NoopTray):  # type: ignore[no-redef]
            pass

else:
    class SystemTrayIcon(_NoopTray):  # type: ignore[no-redef]
        pass

__all__ = ["SystemTrayIcon"]
