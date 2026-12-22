#!/usr/bin/env python3
"""由 ui_kit 的品牌图标渲染器生成 macOS .icns 图标。"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui_kit import render_brand_icon_image  # noqa: E402

ICONSET_ENTRIES = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]


def build_icns(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="standup-icns-") as td:
        iconset = Path(td) / "StandUpReminder.iconset"
        iconset.mkdir(parents=True, exist_ok=True)
        for filename, pixel_size in ICONSET_ENTRIES:
            render_brand_icon_image(pixel_size).save(iconset / filename, format="PNG")
        subprocess.run(
            ["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(output_path)],
            check=True,
        )
    return output_path


def main() -> int:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "assets" / "app_icon.icns"
    build_icns(output)
    print(f"已生成 macOS 图标: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
