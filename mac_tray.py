"""macOS 原生菜单栏状态项（NSStatusBar + NSMenu）。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import objc
from AppKit import (
    NSImage,
    NSImageOnly,
    NSMenu,
    NSMenuItem,
    NSObject,
    NSStatusBar,
    NSVariableStatusItemLength,
)

from config import APP_TITLE
from logger import get_logger

log = get_logger("tray")


def _ensure_tray_icon_file(icon_dir: Path) -> Path | None:
    icon_path = icon_dir / "tray_icon.png"
    try:
        from ui_kit import save_brand_png

        if save_brand_png(icon_path, size=72):
            return icon_path
    except Exception:
        log.exception("生成 macOS 菜单栏图标失败")
    return icon_path if icon_path.exists() else None


class _TrayTarget(NSObject):
    """NSMenu 的 target / delegate。PyObjC 方法名尾随下划线会映射为 ObjC 的冒号选择器。"""

    def initWithController_(self, controller):
        self = objc.super(_TrayTarget, self).init()
        if self is None:
            return None
        self._controller = controller
        return self

    @objc.python_method
    def _dispatch(self, callback_name: str) -> None:
        controller = self._controller
        if controller is not None:
            controller._dispatch(callback_name)

    def openDashboard_(self, _sender) -> None:
        self._dispatch("on_open_dashboard")

    def testAlert_(self, _sender) -> None:
        self._dispatch("on_test_alert")

    def standNow_(self, _sender) -> None:
        self._dispatch("on_stand_now")

    def togglePause_(self, _sender) -> None:
        self._dispatch("on_toggle_pause")

    def resetSitting_(self, _sender) -> None:
        self._dispatch("on_reset")

    def toggleAutostart_(self, _sender) -> None:
        self._dispatch("on_toggle_autostart")

    def openLogs_(self, _sender) -> None:
        self._dispatch("on_open_logs")

    def checkUpdate_(self, _sender) -> None:
        self._dispatch("on_check_update")

    def quitApp_(self, _sender) -> None:
        self._dispatch("on_exit")

    def menuWillOpen_(self, _menu) -> None:
        controller = self._controller
        if controller is not None:
            controller._refresh_menu_state()


class SystemTrayIcon:
    """后台 macOS 菜单栏图标控制器（与 Windows 版本保持相同公开接口）。"""

    def __init__(
        self,
        icon_dir: Path,
        on_open_dashboard: Callable[[], None],
        on_test_alert: Callable[[], None],
        on_stand_now: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_reset: Callable[[], None],
        on_toggle_autostart: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_check_update: Callable[[], None],
        on_exit: Callable[[], None],
        get_is_paused: Callable[[], bool],
        get_is_autostart: Callable[[], bool],
    ) -> None:
        self._icon_path = _ensure_tray_icon_file(icon_dir)
        self._callbacks = {
            "on_open_dashboard": on_open_dashboard,
            "on_test_alert": on_test_alert,
            "on_stand_now": on_stand_now,
            "on_toggle_pause": on_toggle_pause,
            "on_reset": on_reset,
            "on_toggle_autostart": on_toggle_autostart,
            "on_open_logs": on_open_logs,
            "on_check_update": on_check_update,
            "on_exit": on_exit,
        }
        self._get_is_paused = get_is_paused
        self._get_is_autostart = get_is_autostart

        self._status_item = None
        self._menu = None
        self._target = None
        self._pause_item = None
        self._autostart_item = None
        self._tooltip = APP_TITLE
        self.is_active = False

    def _make_item(self, title: str, action: str) -> NSMenuItem:
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
        item.setTarget_(self._target)
        return item

    def _build_menu(self) -> None:
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        menu.addItem_(self._make_item("打开控制面板", "openDashboard:"))
        menu.addItem_(self._make_item("立即测试大屏提醒", "testAlert:"))
        menu.addItem_(self._make_item("立即开始站立倒计时", "standNow:"))
        menu.addItem_(NSMenuItem.separatorItem())

        self._pause_item = self._make_item("暂停久坐监控", "togglePause:")
        menu.addItem_(self._pause_item)
        menu.addItem_(self._make_item("重置当前久坐计时", "resetSitting:"))
        menu.addItem_(NSMenuItem.separatorItem())

        self._autostart_item = self._make_item("登录时自动启动", "toggleAutostart:")
        menu.addItem_(self._autostart_item)
        menu.addItem_(self._make_item("打开运行日志目录", "openLogs:"))
        menu.addItem_(self._make_item("检查更新", "checkUpdate:"))
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(self._make_item("退出久坐提醒", "quitApp:"))

        menu.setDelegate_(self._target)
        self._menu = menu
        self._status_item.setMenu_(menu)
        self._refresh_menu_state()

    def _refresh_menu_state(self) -> None:
        try:
            if self._pause_item is not None:
                self._pause_item.setTitle_(
                    "恢复久坐监控" if self._get_is_paused() else "暂停久坐监控"
                )
            if self._autostart_item is not None:
                self._autostart_item.setState_(1 if self._get_is_autostart() else 0)
        except Exception:
            log.exception("刷新 macOS 菜单栏状态失败")

    def _dispatch(self, callback_name: str) -> None:
        callback = self._callbacks.get(callback_name)
        if callback is None:
            return
        try:
            callback()
        except Exception:
            log.exception("执行菜单栏动作失败: %s", callback_name)

    def start(self) -> None:
        try:
            self._status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(
                NSVariableStatusItemLength
            )
            # 固定 autosaveName，便于 Bartender / Ice 等菜单栏管理器识别并记住显示位置
            self._status_item.setAutosaveName_("StandUpReminder")
            button = self._status_item.button()
            if button is not None:
                button.setToolTip_(self._tooltip)
                if self._icon_path and self._icon_path.exists():
                    image = NSImage.alloc().initWithContentsOfFile_(str(self._icon_path))
                    if image is not None:
                        image.setSize_((18.0, 18.0))
                        image.setTemplate_(False)
                        button.setImage_(image)
                        button.setImagePosition_(NSImageOnly)
                else:
                    button.setTitle_("S")
            self._target = _TrayTarget.alloc().initWithController_(self)
            self._build_menu()
            self.is_active = True
            log.info("macOS 菜单栏图标已注册成功")
        except Exception:
            self.is_active = False
            log.exception("创建 macOS 菜单栏状态项失败")

    def stop(self) -> None:
        self.is_active = False
        try:
            if self._status_item is not None:
                NSStatusBar.systemStatusBar().removeStatusItem_(self._status_item)
        except Exception:
            log.exception("移除 macOS 菜单栏状态项失败")
        self._status_item = None
        self._menu = None
        self._pause_item = None
        self._autostart_item = None
        if self._target is not None:
            self._target._controller = None
        self._target = None

    def update_tooltip(self, text: str) -> None:
        self._tooltip = text[:120]
        if self._status_item is None or not self.is_active:
            return
        try:
            button = self._status_item.button()
            if button is not None:
                button.setToolTip_(self._tooltip)
        except Exception:
            pass

    def show_balloon(self, title: str, message: str) -> None:
        # macOS 的 NSUserNotification 已废弃且需要应用签名授权；这里只记录并更新悬停提示，
        # 主提醒仍由全屏覆盖层/主面板承担，避免系统通知权限弹窗打断用户。
        log.info("菜单栏通知: %s - %s", title, message)
        self.update_tooltip(f"{title} | {message}")
