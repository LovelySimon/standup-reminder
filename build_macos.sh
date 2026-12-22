#!/usr/bin/env bash
# 一键构建 macOS .app、ZIP 与 DMG（需要带 Tkinter 的 Python 3.10+）
set -euo pipefail

cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
VERSION="$("$PYTHON" -c 'from version import APP_VERSION; print(APP_VERSION)')"
ARCH="$(uname -m)"
APP_NAME="StandUpReminder"
APP_PATH="dist/${APP_NAME}.app"
ZIP_PATH="release/${APP_NAME}-v${VERSION}-macOS-${ARCH}.zip"
DMG_PATH="release/${APP_NAME}-v${VERSION}-macOS-${ARCH}.dmg"

if ! "$PYTHON" -c "import tkinter, PIL, AppKit, Quartz" >/dev/null 2>&1; then
  echo "缺少构建依赖：请先安装带 Tkinter 的 Python 3.10+，并执行 pip install -r requirements.txt" >&2
  exit 1
fi
if ! "$PYTHON" -m PyInstaller --version >/dev/null 2>&1; then
  echo "缺少 PyInstaller：请先执行 $PYTHON -m pip install pyinstaller" >&2
  exit 1
fi

mkdir -p release
"$PYTHON" tools/make_icns.py assets/app_icon.icns

"$PYTHON" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "${APP_NAME}" \
  --icon assets/app_icon.icns \
  --osx-bundle-identifier com.standupreminder.app \
  --hidden-import AppKit \
  --hidden-import Foundation \
  --hidden-import Quartz \
  --hidden-import objc \
  --exclude-module numpy \
  --exclude-module matplotlib \
  --exclude-module scipy \
  --exclude-module pandas \
  --exclude-module pytest \
  --exclude-module IPython \
  main.py

"$PYTHON" tools/patch_info_plist.py "${APP_PATH}/Contents/Info.plist" "${VERSION}"
# 修改 Info.plist 后重新做 ad-hoc 签名，保证本机可正常启动
/usr/bin/codesign --force --deep --sign - "${APP_PATH}" >/dev/null

rm -f "${ZIP_PATH}" "${DMG_PATH}"
/usr/bin/ditto -c -k --keepParent "${APP_PATH}" "${ZIP_PATH}"

STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/standup-dmg.XXXXXX")"
trap 'rm -rf "${STAGE_DIR}"' EXIT
cp -R "${APP_PATH}" "${STAGE_DIR}/"
ln -s /Applications "${STAGE_DIR}/Applications"
/usr/bin/hdiutil create \
  -volname "StandUp Reminder" \
  -srcfolder "${STAGE_DIR}" \
  -ov \
  -format UDZO \
  "${DMG_PATH}" >/dev/null

echo "构建完成："
echo "  ${APP_PATH}"
echo "  ${ZIP_PATH}"
echo "  ${DMG_PATH}"
