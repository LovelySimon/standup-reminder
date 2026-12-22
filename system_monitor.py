"""按运行平台导出系统监控接口，供状态机与 UI 统一调用。"""

from __future__ import annotations

import sys

if sys.platform == "win32":
    from win_monitor import (  # noqa: F401
        MonitorRect,
        MonitorSnapshot,
        SystemActivityMonitor,
        enable_high_dpi,
        ensure_single_instance,
        get_monitors,
        play_alert_chime,
        play_complete_chime,
    )
elif sys.platform == "darwin":
    from mac_monitor import (  # noqa: F401
        MonitorRect,
        MonitorSnapshot,
        SystemActivityMonitor,
        enable_high_dpi,
        ensure_single_instance,
        get_monitors,
        play_alert_chime,
        play_complete_chime,
    )
else:
    raise RuntimeError("StandUp Reminder 当前仅提供 Windows 与 macOS 版本")

__all__ = [
    "MonitorRect",
    "MonitorSnapshot",
    "SystemActivityMonitor",
    "enable_high_dpi",
    "ensure_single_instance",
    "get_monitors",
    "play_alert_chime",
    "play_complete_chime",
]
