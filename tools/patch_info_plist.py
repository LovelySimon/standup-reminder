#!/usr/bin/env python3
"""为 PyInstaller 生成的 macOS .app 写入版本号与显示名称。"""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: patch_info_plist.py <Info.plist> <version>", file=sys.stderr)
        return 2
    plist_path = Path(sys.argv[1])
    version = sys.argv[2]
    payload = plistlib.loads(plist_path.read_bytes())
    payload["CFBundleShortVersionString"] = version
    payload["CFBundleVersion"] = version
    payload["LSMinimumSystemVersion"] = "12.0"
    payload["CFBundleDisplayName"] = "久坐提醒助手"
    payload["NSHighResolutionCapable"] = True
    plist_path.write_bytes(plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
