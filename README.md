# 久坐提醒助手 (StandUp Reminder)

一款轻量、优雅、真正懂「看视频也算久坐」的 Windows 后台久坐监控与站立倒计时工具。  
v1.2.0 换上 **「松间夜营 · Pinewood Nights」** 新界面：一盏由 Blender 建模并循环渲染的篝火，陪你从屏幕前站起来，去火边歇一会儿。

> **立即下载安装（Windows 10 / 11 64 位，免装 Python）**：  
> 前往 [Releases 最新版本页面](https://github.com/LovelySimon/standup-reminder/releases/latest) 下载 **`StandUpReminder_Setup_v1.2.0.exe`**，双击即可按中文向导一键安装使用！
>
> **macOS 版本（独立分支，Apple Silicon）**：  
> 前往 [v1.1.3 Releases 页面](https://github.com/LovelySimon/standup-reminder/releases/tag/v1.1.3) 下载 **`StandUpReminder-v1.1.3-macOS-arm64.dmg`**（或 `.zip`），打开后把 `StandUpReminder.app` 拖入「应用程序」。  
> macOS 代码独立维护在 [`feat/macos-v1.1.3`](https://github.com/LovelySimon/standup-reminder/tree/feat/macos-v1.1.3) 分支，不覆盖 `main` 的 Windows 代码；Windows 与 macOS 共用同一版本号和 Release 页面。

![沉浸模式 · 松间篝火](docs/screenshots/immersive.png)

---

## 核心特性

1. **后台无感监控真实电脑操控**
   - 常驻 Windows 右下角系统托盘，关闭主窗自动最小化到托盘；后台静默时 CPU 占用极低（实测约 **`0.03%`**，沉浸动图仅在面板可见时播放）。
   - 基于 Windows 原生 `GetLastInputInfo` 监控活跃度，**不记录任何键盘内容、零联网上报**，纯本地保护隐私。
   - 自动识别锁屏、屏保与离开状态：离开电脑超过 **2 分钟**（可自定义）自动视为已起身休息，清零久坐计时。

2. **精准识别“正在看视频”（不动键鼠也计入久坐）**
   - 通过 **Windows WASAPI 逐进程音频检测 + 全屏视频窗口检测 + 静音片段缓冲**，即使看 B 站、YouTube、长视频或网课全程不碰鼠标键盘，也能准确计入连续久坐时间。
   - 默认过滤常见纯音乐播放器（网易云音乐、QQ 音乐、Spotify、酷狗等），避免离开座位放歌误判；也可在设置中一键切换为“所有声音视为活跃”。

3. **满 40 分钟大屏提醒 + 站立倒计时**
   - 操控电脑 + 观看视频累计满 **40 分钟**（可自由调节），在所有显示器弹出契合夜营主题的全屏提醒，并展示本次操控 / 看视频时长构成与护眼拉伸建议。
   - 点击 **「我站起来了」**（或按 `Enter` / `空格`）立即进入超大字号宋体倒计时，站在几米外也一眼看清。
   - 一键切换 **1 分钟 / 2 分钟 / 3 分钟 / 5 分钟** 或 **+1 分钟**，支持「稍后 5 分钟提醒」与可选「提前回座动键鼠自动暂停倒计时」。

4. **松间夜营 · 新视觉与 Blender 篝火沉浸模式（v1.2.0 新增）**
   - **全新主界面**：思源宋体标题与计时数字、毛玻璃卡片、细金边、自绘线性图标与「林间刻度」表盘；普通模式是一幅安静的暮色营地静帧。
   - **沉浸模式**：点击右上角「沉浸模式」或底部「点亮篝火」，主窗口立即切换为无边框全屏，整屏**只显示** 8 秒无缝循环的 Blender 篝火动图与居中的计时圆圈（数字、目标与状态都收在圈内），不再显示卡片、标题、状态胶囊与按钮——火焰摇曳、木柴燃烧、火星与薄烟上升、萤火虫和帐篷暖光。
   - **退出沉浸**：按 `Esc` 立即停止动图并还原原窗口大小、位置与标题栏；`immersive_mode` 自动保存，下次启动延续上次选择。
   - **其他界面为静态篝火**：普通主面板保持暮色营地静帧，全屏提醒、站立倒计时、完成页与副屏使用静态篝火海报，均不播放动图；放大计时仍可在普通面板中铺开表盘。
   - 沉浸动图聚焦 12fps、失焦自动降到 4fps、最小化托盘暂停；动图资源缺失时回退到静态海报。

5. **现代桌面体验 + 一键检查更新 + 自动清理日志**
   - Windows 10/11 原生深色标题栏 + 3x 超采样渲染 + 药丸滑动开关与步进器，所有规则修改即时自动保存。
   - 内置 GitHub Releases **自动检查更新与一键下载覆盖升级**（带 SHA-256 完整性校验）。
   - 完整记录运行轨迹与异常堆栈（`%LOCALAPPDATA%\StandUpReminder\logs\standup.log`），单文件 1 MB 自动轮转、总空间默认上限 **5 MB** / 保留 **7 天**，定时自动清理。

---

## 界面预览

| 沉浸模式 · 松间篝火 | 放大计时（松间篝火大计时） |
| --- | --- |
| ![沉浸模式](docs/screenshots/immersive.png) | ![赏火模式](docs/screenshots/focus.png) |

| 普通模式 · 暮色松林 | 今日林间手记 / 节律设置 |
| --- | --- |
| ![普通模式](docs/screenshots/normal.png) | ![偏好设置](docs/screenshots/preferences.png) |

| 久坐提醒（全屏） | 站立倒计时（全屏） |
| --- | --- |
| ![全屏提醒](docs/screenshots/alert.png) | ![站立倒计时](docs/screenshots/countdown.png) |

> 更多设计说明、色板、组件与资源出处见 [`docs/DESIGN.md`](docs/DESIGN.md)。

### 沉浸模式怎么用

- **进入沉浸**：右上角「沉浸模式」或底部「点亮篝火」→ 无边框全屏只显示动态篝火与居中计时圆圈，没有其他面板元素。
- **其他界面**：普通主面板、全屏提醒、站立倒计时、完成页与副屏都只显示静态篝火画面。
- **退出**：按 `Esc` 停止动图并恢复原窗口；也可从托盘退出程序。
- 选择会写入配置，下次启动自动延续；若动图资源缺失，沉浸全屏退回静态篝火海报，不会崩溃或黑屏。

---

## 下载与安装（普通用户推荐）

1. 打开本仓库右侧或顶部的 **[Releases](https://github.com/LovelySimon/standup-reminder/releases/latest)** 页面；
2. 下载 **`StandUpReminder_Setup_v1.2.0.exe`**；
3. 双击运行安装向导，可勾选创建桌面快捷方式与开机自动启动；
4. 随时可在 Windows「设置 → 应用」或开始菜单标准卸载。

---

## macOS 版本（Apple Silicon）

macOS 版代码位于独立分支 [`feat/macos-v1.1.3`](https://github.com/LovelySimon/standup-reminder/tree/feat/macos-v1.1.3)，与 Windows 同版本 v1.1.3，当前构建面向 **macOS 12+ / Apple Silicon（arm64）**。`main` 分支继续专注 Windows 版本。

1. 打开 [v1.1.3 Releases 页面](https://github.com/LovelySimon/standup-reminder/releases/tag/v1.1.3)；
2. 下载 `StandUpReminder-v1.1.3-macOS-arm64.dmg`（或 `StandUpReminder-v1.1.3-macOS-arm64.zip`）；
3. 打开 DMG，把 `StandUpReminder.app` 拖入「应用程序」；
4. 从「应用程序」或 Spotlight 启动，菜单栏会出现应用图标，主控面板可随时打开；
5. 在应用「检测与偏好」中可开启「登录时自动启动」，应用会写入 `~/Library/LaunchAgents/com.standupreminder.app.plist`。

macOS 版特性：

- 原生菜单栏图标与菜单（打开面板、测试提醒、立即站立、暂停/恢复、重置、自启动、日志、更新、退出）；
- CoreGraphics 键鼠空闲/锁屏/显示器休眠检测，CoreAudio 逐进程输出流检测（macOS 14.2+，旧系统自动回退）+ 全屏视频窗口检测；
- 多显示器全屏提醒覆盖层（置顶到菜单栏之上并支持键盘快捷键）、原生深色标题栏、系统提示音、单实例保护；
- 适配 v1.1.3 单画布响应式主控面板、3D 按钮、计时器放大与新图标；
- 数据目录：`~/Library/Application Support/StandUpReminder`；日志：该目录下 `logs/standup.log`。

已知限制与构建说明详见分支文档：[macOS 分支 README](https://github.com/LovelySimon/standup-reminder/blob/feat/macos-v1.1.3/README.md)。当前 DMG 为 ad-hoc 签名，首次从网络下载后可在 Finder 中右键应用选择「打开」；构建 Apple Silicon 与 Intel 双架构安装包时，请分别在对应架构机器上运行 `build_macos.sh`。

---

## 源码运行与自行打包（开发者）

### 环境要求
- Windows 10 / 11 (64-bit)
- Python 3.10+（推荐 3.11），运行时依赖 `Pillow`（高精抗锯齿图标、表盘、毛玻璃与动图解码）：
  ```powershell
  pip install pillow
  ```
- 仅重新渲染篝火资产时需要 **Blender 5.3+**（本项目使用 Blender 5.3.1 / Eevee + Pillow 后期）；运行应用不需要 Blender。

### 从源码启动
```powershell
# 正常启动（打开主控面板；默认普通模式）
python main.py

# 启动后直接静默驻留托盘
python main.py --minimized

# 立即预览全屏提醒与倒计时效果
python main.py --test-alert
```
也可以直接双击 [启动久坐提醒.vbs](启动久坐提醒.vbs) 无黑框启动。

### 运行单元测试
```powershell
python -m unittest discover -s tests -v
```
覆盖：配置读写、久坐/视频/站立状态机、日志轮转、更新校验，以及沉浸模式配置、Blender 动图契约（96 帧 / 900×600 / 8s）、首尾循环无缝性、封面裁切、图标与毛玻璃不变量。

### 重新生成 Blender 篝火资产（可选）
```powershell
D:\blender\blender.exe -b --factory-startup --python tools\blender\build_campfire.py
```
脚本会重建场景、保存 `.blend`、逐帧渲染并以后期处理生成 `campfire_loop.webp` / `campfire_poster.png` / `campfire_dusk.png`（以及预览 GIF）。工作帧位于 `build/campfire/` 或 `.tmp/campfire/`，不会进入运行时包。

### 一键重新构建 Windows 安装包
版本号统一在 [version.py](version.py) 中维护；构建脚本会自动把 `assets/ambient` 加入 PyInstaller 数据目录，并重新生成应用图标：
```powershell
pip install pyinstaller
winget install --id JRSoftware.InnoSetup -e
powershell -ExecutionPolicy Bypass -File build_installer.ps1
```
打包完成后安装包会生成在 `release/StandUpReminder_Setup_v<版本号>.exe`。

---

## 美化资源与灵感出处

本次改版先做了视觉与动效资源搜集，再落地为原创界面与 3D 资产；没有直接拷贝第三方图片/图标/代码：

- **字体**：[Noto Serif SC 思源宋体](https://fonts.google.com/noto/specimen/Noto+Serif+SC)（OFL 1.1）用于标题与数字，系统优先加载并带中文衬线降级链；正文 Microsoft YaHei UI / Bahnschrift。
- **氛围参考**：[Trail Wind – Camping Booking App UI](https://dribbble.com/shots/26076152-Camping-Mobile-App-UI)（深色户外营地、插画暖场、编辑式数据）；[Campfire Night · ShinUI](https://shinozaki.design/components/campfire-night)（火焰层次、火星、呼吸光晕、少量星点）。
- **特效/动效参考**：[Flame Effect with Embers · CodePen](https://codepen.io/orange_code/pen/qBXLPPzP)（火焰与余烬生命周期）；[Ambient Flow](https://github.com/AgastyaTeja1/project-2026-06-28-ambient-flow)（极光/篝火氛围上的深色玻璃与克制流动感）。
- **图标语言**：[Lucide Icons](https://lucide.dev/)（ISC）的圆角线性风格；实际 20 个图标由本项目在 `ui_kit.render_line_icon` 中用 Pillow 自绘。
- **3D 制作**：[Blender](https://www.blender.org/) 5.3.1 + Eevee；篝火、木柴、石圈、松林、帐篷、星空、余烬与动效均为本项目原创建模渲染。

完整色板、布局、动效与许可说明见 [`docs/DESIGN.md`](docs/DESIGN.md)。

---

## 目录结构

```text
standup-reminder/
├── main.py                     # 应用入口、单实例保护、后台采样与调度
├── version.py                  # 单一数据源版本号与 GitHub 发布元数据
├── updater.py                  # 内置检查更新、SHA-256 校验与一键下载升级
├── config.py                   # 配置/今日统计持久化、immersive_mode 与开机自启
├── win_monitor.py              # Win32 键鼠、锁屏、WASAPI 音频与多显示器检测
├── tracker.py                  # 久坐、看视频、离开重置与站立倒计时状态机
├── ambient.py                  # 篝火 WebP 按需解码、cover 裁切、静帧与离线降级
├── ui_kit.py                   # 夜营色板/字体链、自绘图标、表盘、毛玻璃与品牌徽章
├── dashboard.py                # 松间夜营主控面板、沉浸/赏火模式与即时生效设置
├── overlay.py                  # 多屏篝火海报提醒、站立倒计时与完成页
├── tray.py                     # 原生 Win32 系统托盘图标与右键菜单
├── logger.py                   # 轮转日志、全局异常捕获与空间/过期定时清理
├── assets/
│   ├── app_icon.ico            # 新「松月篝火」多分辨率图标
│   └── ambient/                # Blender 篝火循环 WebP、poster/dusk 静帧、.blend
├── tools/blender/build_campfire.py  # 可复现的 Blender 建模/渲染/后期脚本
├── docs/                       # 设计说明与实机截图
├── tests/                      # 状态机、日志、更新与沉浸视觉资产测试
├── installer.iss               # Inno Setup 6 安装向导配置脚本
└── build_installer.ps1         # 一键构建 exe + Setup 安装包脚本
```

## License

[MIT License](LICENSE)
