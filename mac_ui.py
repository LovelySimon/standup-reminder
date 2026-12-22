"""macOS 原生窗口适配：全屏提示层置顶到菜单栏之上、无边框窗口可接收键盘焦点、Dock 图标。"""

from __future__ import annotations

import ctypes
from pathlib import Path
from typing import Any

from logger import get_logger

log = get_logger("mac_ui")

_keyable_patch_attempted = False
_keyable_callback_refs: list[Any] = []


def _make_tk_borderless_windows_keyable() -> None:
    """让 Tk 的无边框 Toplevel 能成为 key window（否则全屏提示层收不到键盘快捷键）。

    仅替换 Tk 自己实现的 `canBecomeKeyWindow`，不触碰 NSWindow 的 main window 路由，
    也不修改系统文件。
    """
    global _keyable_patch_attempted
    if _keyable_patch_attempted:
        return
    _keyable_patch_attempted = True
    try:
        libobjc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        libobjc.objc_getClass.argtypes = [ctypes.c_char_p]
        libobjc.objc_getClass.restype = ctypes.c_void_p
        libobjc.sel_registerName.argtypes = [ctypes.c_char_p]
        libobjc.sel_registerName.restype = ctypes.c_void_p
        libobjc.class_getInstanceMethod.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        libobjc.class_getInstanceMethod.restype = ctypes.c_void_p
        libobjc.method_setImplementation.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        libobjc.method_setImplementation.restype = ctypes.c_void_p

        tk_window_class = libobjc.objc_getClass(b"TKWindow")
        if not tk_window_class:
            return
        callback_type = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        method = libobjc.class_getInstanceMethod(
            tk_window_class, libobjc.sel_registerName(b"canBecomeKeyWindow")
        )
        if not method:
            return
        callback = callback_type(lambda _self, _cmd: True)
        _keyable_callback_refs.append(callback)  # 防止回调被 GC
        libobjc.method_setImplementation(method, ctypes.cast(callback, ctypes.c_void_p))
    except Exception:
        log.exception("启用 macOS 无边框窗口键盘焦点失败，鼠标按钮仍可正常使用")


def _appkit():
    try:
        import AppKit  # type: ignore

        return AppKit
    except Exception:
        return None


def _find_native_window(title: str):
    appkit = _appkit()
    if appkit is None:
        return None
    try:
        for window in appkit.NSApp.windows():
            if str(window.title()) == title:
                return window
    except Exception:
        log.exception("查找 macOS 原生窗口失败: %s", title)
    return None


def configure_overlay_window(
    tk_window: Any,
    title: str,
    monitor: Any,
    screen_height: int,
    make_key: bool = False,
) -> bool:
    """把 Tk 覆盖层窗口提升到菜单栏之上，并精确铺满目标显示器。"""
    appkit = _appkit()
    if appkit is None:
        return False
    try:
        _make_tk_borderless_windows_keyable()
        native = _find_native_window(title)
        if native is None:
            return False

        native.setLevel_(appkit.NSStatusWindowLevel + 1)
        behavior = (
            appkit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | appkit.NSWindowCollectionBehaviorFullScreenAuxiliary
            | appkit.NSWindowCollectionBehaviorStationary
        )
        native.setCollectionBehavior_(behavior)
        native.setHidesOnDeactivate_(False)
        native.setCanHide_(False)
        native.setHasShadow_(False)

        # NSWindow 使用左下角为原点；Tk / CGDisplay 使用左上角为原点。
        frame = appkit.NSMakeRect(
            float(monitor.left),
            float(screen_height - (monitor.top + monitor.height)),
            float(monitor.width),
            float(monitor.height),
        )
        native.setFrame_display_(frame, True)
        if make_key:
            appkit.NSApp.activateIgnoringOtherApps_(True)
            native.makeKeyAndOrderFront_(None)
        else:
            native.orderFrontRegardless()
        return True
    except Exception:
        log.exception("配置 macOS 覆盖层窗口失败: %s", title)
        return False


def activate_macos_app() -> None:
    appkit = _appkit()
    if appkit is None:
        return
    try:
        appkit.NSApp.activateIgnoringOtherApps_(True)
    except Exception:
        log.exception("激活 macOS 应用失败")


def set_macos_app_icon(icon_path: Path | str) -> None:
    appkit = _appkit()
    if appkit is None:
        return
    path = Path(icon_path)
    if not path.exists():
        return
    try:
        image = appkit.NSImage.alloc().initWithContentsOfFile_(str(path))
        if image is not None:
            appkit.NSApplication.sharedApplication().setApplicationIconImage_(image)
    except Exception:
        log.exception("设置 macOS Dock 图标失败: %s", path)
