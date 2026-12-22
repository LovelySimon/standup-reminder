"""跨平台基础能力：平台识别、文件打开、发布资源筛选与 Tk 屏幕几何换算。"""

from __future__ import annotations

import os
import platform as _platform
import subprocess
import sys
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
PLATFORM_KEY = "windows" if IS_WINDOWS else "macos" if IS_MACOS else sys.platform
PLATFORM_NAME = "Windows" if IS_WINDOWS else "macOS" if IS_MACOS else sys.platform


def current_platform_key() -> str:
    return PLATFORM_KEY


def normalize_arch(arch: str | None = None) -> str:
    value = (arch or _platform.machine() or "").lower()
    if value in ("aarch64", "arm64"):
        return "arm64"
    if value in ("x86_64", "amd64", "x64"):
        return "x86_64"
    return value


def default_release_asset_name(
    version: str,
    platform_key: str | None = None,
    arch: str | None = None,
) -> str:
    """在无法解析附件列表时，按平台/架构给出默认安装包文件名。"""
    key = (platform_key or PLATFORM_KEY).lower()
    if key == "windows":
        return f"StandUpReminder_Setup_v{version}.exe"
    if key == "macos":
        return f"StandUpReminder-v{version}-macOS-{normalize_arch(arch) or 'arm64'}.dmg"
    return ""


def open_path(path: Path | str) -> None:
    """使用系统默认方式打开目录或文件（Finder / 资源管理器 / xdg-open）。"""
    target = str(path)
    if IS_WINDOWS:
        os.startfile(target)  # type: ignore[attr-defined]
    elif IS_MACOS:
        subprocess.Popen(["open", target], close_fds=True)
    else:
        subprocess.Popen(["xdg-open", target], close_fds=True)


def pick_release_asset(
    assets: list[dict[str, Any]],
    platform_key: str | None = None,
    arch: str | None = None,
) -> dict[str, Any] | None:
    """从 GitHub Release 资源中挑选当前平台应使用的安装包。

    选择顺序保持与旧版本兼容：
    - Windows: Setup*.exe > 其他 .exe
    - macOS: 名称带 macOS 标识的 .dmg > .pkg > .zip，其次无标识但为 .dmg/.pkg 的资源；
      同时跳过与当前 CPU 架构明显不匹配的安装包（universal 通用包兼容所有架构）
    """
    key = (platform_key or PLATFORM_KEY).lower()
    items = [a for a in assets if isinstance(a, dict)]
    if key == "windows":
        for asset in items:
            name = str(asset.get("name") or "").lower()
            if name.endswith(".exe") and "setup" in name:
                return asset
        for asset in items:
            name = str(asset.get("name") or "").lower()
            if name.endswith(".exe"):
                return asset
        return None

    if key == "macos":
        host_arch = normalize_arch(arch)
        mac_markers = ("macos", "mac-", "-mac", "_mac", "darwin", "osx", "mac.")
        ranked: list[tuple[int, dict[str, Any]]] = []
        for asset in items:
            name = str(asset.get("name") or "").lower()
            if name.endswith(".dmg"):
                suffix_rank = 0
            elif name.endswith(".pkg"):
                suffix_rank = 1
            elif name.endswith(".zip"):
                suffix_rank = 2
            else:
                continue
            marked = any(marker in name for marker in mac_markers) or name.startswith("mac")
            if not marked and suffix_rank > 1:
                continue
            if not marked:
                # .dmg/.pkg 基本只用于 macOS，即使文件名没写 mac 也可以作为兜底
                suffix_rank += 3

            if "universal" in name:
                asset_arch = "universal"
            elif "arm64" in name or "aarch64" in name or "apple-silicon" in name:
                asset_arch = "arm64"
            elif "x86_64" in name or "x64" in name or "intel" in name or "amd64" in name:
                asset_arch = "x86_64"
            else:
                asset_arch = ""
            if host_arch and asset_arch and asset_arch not in (host_arch, "universal"):
                continue
            arch_penalty = 1 if asset_arch == "universal" else 0
            ranked.append((suffix_rank + arch_penalty, asset))
        if ranked:
            ranked.sort(key=lambda item: item[0])
            return ranked[0][1]
    return None


def tk_geometry(
    left: int,
    top: int,
    width: int,
    height: int,
    screen_width: int,
    screen_height: int,
) -> str:
    """将绝对屏幕坐标转换为 macOS Tk `WxH±X±Y` 几何字符串。

    macOS 上 Tk 的负数偏移表示「距屏幕右/下边缘的距离」，而不是负的绝对坐标；
    多显示器位于主屏左侧或上方时必须按此换算，否则窗口会落到错误位置。
    Windows 则保留原项目的 `+{left}+{top}` 写法（负坐标由窗口管理器处理）。
    """
    x_part = f"+{left}" if left >= 0 else f"-{screen_width - (left + width)}"
    y_part = f"+{top}" if top >= 0 else f"-{screen_height - (top + height)}"
    return f"{width}x{height}{x_part}{y_part}"
