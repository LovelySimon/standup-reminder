# 久坐提醒助手 (StandUp Reminder)

一款轻量、优雅、真正懂「看视频也算久坐」的后台久坐监控与站立倒计时工具，现支持 **Windows 10/11** 与 **macOS 12+（Apple Silicon；Intel 可按源码说明自行构建）**。

> **下载安装（Windows 与 macOS 共用同一版本号与 Release 页面）**：
> 前往 [v1.1.3 Releases 页面](https://github.com/LovelySimon/standup-reminder/releases/tag/v1.1.3)
> - Windows：下载 **`StandUpReminder_Setup_v1.1.3.exe`**，双击按向导安装；
> - macOS：下载 **`StandUpReminder-v1.1.3-macOS-arm64.dmg`**（或 `.zip`），打开后把应用拖入「应用程序」即可。

---

## 核心特性

1. **后台无感监控真实电脑操控**
   - 常驻 Windows 系统托盘 / macOS 菜单栏，关闭主窗自动隐藏；Windows 实测后台 CPU 占用仅约 **`0.03%`**。
   - 原生键鼠空闲检测：Windows 使用 `GetLastInputInfo`，macOS 使用 CoreGraphics。**不记录任何键盘内容、零联网上报**，纯本地保护隐私。
   - 自动识别锁屏、屏保与离开状态：离开电脑超过 **2 分钟**（可自定义）自动视为已起身休息，清零久坐计时；macOS 同时识别显示器休眠与快速切换用户。

2. **精准识别“正在看视频”（不动键鼠也计入久坐）**
   - **Windows**：WASAPI 逐进程音频检测 + 全屏视频窗口检测 + 静音片段缓冲，看 B 站、YouTube、长视频或网课全程不碰鼠标键盘也能准确计时。
   - **macOS**：CoreAudio 逐进程输出音频检测（macOS 14.2+） + `CGWindowList` 全屏视频窗口检测 + 静音片段缓冲。
   - 默认过滤常见纯音乐播放器（网易云音乐、QQ 音乐、Spotify、Apple Music 等），避免离开座位放歌误判；也可在设置中一键切换为“所有声音视为活跃”。
   - macOS 14.2 之前没有逐进程音频公共接口，会自动回退为“默认输出设备正在播放 + 前台应用判断”，功能仍可用；升级系统后自动启用逐进程识别。macOS 公共 API 只暴露逐进程输出流是否运行，不提供逐进程音量峰值；若会议/播放器长时间保持静音输出流，可能仍被判定为媒体活跃。
   - macOS 不弹辅助功能/录屏权限请求，未授权屏幕录制时窗口标题不可读，会改用应用名称完成识别。

3. **满 40 分钟大屏醒目提醒 + 站立倒计时**
   - 操控电脑 + 观看视频累计满 **40 分钟**（可自由调节），在所有显示器弹出高对比度全屏提醒，并展示本次操控/看视频时长构成与护眼拉伸建议。
   - macOS 提示层会置顶到菜单栏与 Dock 之上，并主动获取键盘焦点；点击 **「我站起来了」**（或按 `Enter` / `空格`）立即进入超大字号精密表盘倒计时。
   - 一键切换 **1 分钟 / 2 分钟 / 3 分钟 / 5 分钟** 或 **+1 分钟**，支持「稍后 5 分钟提醒」与可选「提前回座动键鼠自动暂停倒计时」。

4. **现代深色桌面体验 + 内置检查更新 + 自动清理日志**
   - 单画布响应式主控面板，可自由拖拽缩放并自动记住窗口尺寸；原生深色标题栏（Windows DWM / macOS dark appearance）、3x 超采样抗锯齿天文台表盘、药丸滑动开关与步进器，所有规则修改即时自动保存。
   - 内置 GitHub Releases **检查更新与下载**（带 SHA-256 完整性校验）：Windows 下载后直接启动安装向导；macOS 自动挑选 DMG/PKG/ZIP 更新包，校验完成后用系统默认程序打开。
   - 完整记录运行轨迹与异常堆栈：源码运行日志位于 `data/logs/standup.log`；安装版 Windows 位于 `%LOCALAPPDATA%\StandUpReminder\logs\standup.log`，macOS 位于 `~/Library/Application Support/StandUpReminder/logs/standup.log`。单文件 1 MB 自动轮转、总空间默认上限 **5 MB** / 保留 **7 天**，定时自动清理。

---

## 下载与安装（普通用户推荐）

### Windows 10 / 11（64 位）
1. 打开 [v1.1.3 Releases 页面](https://github.com/LovelySimon/standup-reminder/releases/tag/v1.1.3)；
2. 下载 `StandUpReminder_Setup_v1.1.3.exe`；
3. 双击运行安装向导，可勾选创建桌面快捷方式与开机自动启动；
4. 随时可在 Windows「设置 → 应用」或开始菜单标准卸载。

### macOS 12+（Apple Silicon）
1. 打开同一 [v1.1.3 Releases 页面](https://github.com/LovelySimon/standup-reminder/releases/tag/v1.1.3)，下载 `StandUpReminder-v1.1.3-macOS-arm64.dmg`（或 `.zip`）；
2. 打开 DMG，把 `StandUpReminder.app` 拖入「应用程序」；
3. 从「应用程序」或 Spotlight 启动，菜单栏会出现应用图标，主控面板可随时打开；
4. 如需登录时自动启动，在应用「检测与偏好」中打开「登录时自动启动」，应用会写入 `~/Library/LaunchAgents/com.standupreminder.app.plist`；
5. 如果使用 Bartender / Ice / Hidden Bar 等菜单栏管理工具，请在对应工具中允许或显示 `StandUpReminder` 的状态项。

> 当前官方发布包为 Apple Silicon（arm64）构建；Intel 机器请参考本文「一键构建 macOS 应用」在对应架构机器上自行构建。

> macOS 版不申请系统通知权限：更新检测结果和最小化提示会写入运行日志，并显示在菜单栏图标悬停提示与主控面板中。

> 当前 DMG 使用本机 ad-hoc 签名；首次从网络下载后若系统提示无法验证开发者，可在 Finder 中右键应用选择「打开」。对外分发时建议按常规流程使用 Developer ID 签名与公证。

---

## 从源码运行（开发者）

### 环境要求
- Windows 10 / 11 (64-bit) 或 macOS 12+ (Apple Silicon；Intel 需在对应架构机器上构建)
- Python 3.10+，并带有 Tkinter（macOS 建议使用 python.org 官方安装包；Homebrew Python 需另装对应的 `python-tk`）
- 安装依赖：

```bash
# Windows 与 macOS 通用（macOS 会额外安装 PyObjC 原生菜单栏/窗口依赖）
pip install -r requirements.txt
```

Windows 也可以继续只执行 `pip install pillow`。

### 从源码启动

macOS：
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python main.py                 # 打开主控面板
python main.py --minimized     # 启动后直接驻留菜单栏
python main.py --test-alert    # 立即预览全屏提醒
python main.py --sit-minutes 1 # 临时把久坐阈值设为 1 分钟，便于验收
```

Windows：
```powershell
python main.py
python main.py --minimized
python main.py --test-alert
```

Windows 也可以直接双击 [启动久坐提醒.vbs](启动久坐提醒.vbs) 无黑框启动。

> 调试/测试时可用环境变量 `STANDUP_REMINDER_DATA_DIR` 指定独立的数据目录，避免污染正式配置与统计。

### 运行测试

```bash
# 单元测试（Windows / macOS 均可运行）
python -m unittest discover -s tests -v

# GUI 冒烟测试：需要桌面会话，验证主控面板、全屏覆盖层、键盘快捷键与托盘/菜单栏
RUN_GUI_TESTS=1 python -m unittest discover -s tests -p "test_ui_smoke.py" -v
```

Windows PowerShell 设置环境变量的写法：`$env:RUN_GUI_TESTS="1"; python -m unittest discover -s tests -p "test_ui_smoke.py" -v`。

### 一键重新构建 Windows 安装包
版本号统一在 [version.py](version.py) 中维护，修改 `APP_VERSION` 后运行构建脚本，应用内显示、安装向导与输出文件名会自动同步：
```powershell
pip install pyinstaller
winget install --id JRSoftware/InnoSetup -e
powershell -ExecutionPolicy Bypass -File build_installer.ps1
```
输出：`release/StandUpReminder_Setup_v<版本号>.exe`。

### 一键构建 macOS 应用
```bash
pip install pyinstaller
./build_macos.sh
```
脚本会生成 `.icns` 图标、构建 `dist/StandUpReminder.app`，并输出：
- `release/StandUpReminder-v<版本号>-macOS-<arch>.zip`
- `release/StandUpReminder-v<版本号>-macOS-<arch>.dmg`

PyInstaller 默认构建当前机器架构；发布 Apple Silicon 与 Intel 双架构安装包时，请分别在对应架构的机器上运行构建脚本（应用内更新器会按 CPU 架构挑选匹配的 DMG/PKG/ZIP）。

---

## 目录结构

```text
standup-reminder/
├── main.py                # 应用入口、单实例保护、后台采样与调度
├── version.py             # 单一数据源版本号与 GitHub 发布元数据
├── updater.py             # 检查更新、按平台选择安装包、SHA-256 校验与打开更新
├── config.py              # 配置/统计持久化、Windows 注册表与 macOS LaunchAgent 自启动
├── platform_support.py    # 平台识别、资源选择、文件打开与多屏坐标换算
├── system_monitor.py      # 按平台导出系统监控接口
├── win_monitor.py         # Win32 键鼠、锁屏、WASAPI 音频与多显示器检测
├── mac_monitor.py         # CoreGraphics/CoreAudio 监控、单实例保护与 macOS 提示音
├── tracker.py             # 久坐、看视频、离开重置与站立倒计时状态机
├── ui_kit.py              # Pillow 超采样渲染引擎、桌面控件与字体/标题栏适配
├── dashboard.py           # 主控面板与即时生效设置界面
├── overlay.py             # 多屏全屏提醒与超大字号倒计时覆盖层
├── mac_ui.py              # macOS 原生窗口层级、键盘焦点与 Dock 图标
├── tray.py                # Windows 原生系统托盘图标与右键菜单
├── mac_tray.py            # macOS NSStatusBar 菜单栏状态项与菜单
├── system_tray.py         # 按平台导出托盘实现（PyObjC 缺失时优雅降级）
├── logger.py              # 轮转日志、全局异常捕获与空间/过期定时清理
├── build_installer.ps1    # Windows exe + Setup 构建脚本
├── build_macos.sh         # macOS .app + ZIP + DMG 构建脚本
├── requirements.txt       # Pillow + macOS PyObjC 依赖
├── assets/                # 应用图标（.ico / .icns）
├── tools/                 # macOS 图标与 Info.plist 构建辅助脚本
├── installer.iss          # Inno Setup 6 安装向导配置脚本
└── tests/                 # 状态机、日志、更新、跨平台与可选 GUI 冒烟测试
```

## License

[MIT License](LICENSE)
