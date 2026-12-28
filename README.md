# 久坐提醒助手 (StandUp Reminder)

一款轻量、优雅、真正懂「看视频也算久坐」的 Windows 后台久坐监控与站立倒计时工具。  
v1.2.1 在 **「松间夜营 · Pinewood Nights」** 的基础上加入 **读书模式（纯计时）**，放大右侧控制区字号并让倒计时数字与提示完整收进表盘圆圈。v1.2.2 进一步把沉浸模式大数字改为 FreeType 3× 超采样合成（边缘更顺滑），并修复系统代理异常时更新检查显示“无法连接 GitHub”的问题。

> **立即下载安装（Windows 10 / 11 64 位，免装 Python）**：  
> 前往 [Releases 最新版本页面](https://github.com/LovelySimon/standup-reminder/releases/latest) 下载 **`StandUpReminder_Setup_v1.2.2.exe`**，双击即可按中文向导一键安装使用！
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

5. **读书模式 · 专注时只计时，不再监控键鼠与视频（v1.2.1 新增）**
   - 点击顶部「读书模式」药丸、在「检测与偏好」打开首项开关，或在托盘右键菜单勾选「读书模式（纯计时）」即可开启，三处实时同步并自动保存。
   - 开启后完全忽略键鼠、视频、锁屏与离开信号，只按真实时间累计读书专注时长；达到阈值照常大屏提醒，稍后提醒也按纯时间倒计时，绝不触发离开自动清零。
   - 读书期间后台跳过键鼠与 WASAPI 采样；站立倒计时为纯粹倒计时，不再出现防偷懒暂停。手动暂停 / 继续 / 重置仍照常生效。
   - 主面板状态胶囊、表盘、图例与全屏提醒均切换为护眼苔绿读书配色；提醒页会显示本次「读书专注 XX 分钟」，托盘悬浮提示显示 `读书模式 · 纯计时`。
   - 可随时开启 / 关闭；切换时保留当前已累计的久坐进度，并清理旧的感知缓存。

6. **更大字号与更稳的倒计时排版（v1.2.1 新增）**
   - 右侧「今日林间手记」与「计时规则 / 检测与偏好」整体放大字号，步进器、默认站立胶囊与开关同步舒展；窄窗口自动切换 2×2 数据格与紧凑行距，不重叠、不裁切。
   - 全屏站立倒计时按真实字体宽高与圆环内径自动选择字号，并把数字与目标提示作为一个整体在圈内居中；小屏与高 DPI 下不再溢出或压线。

7. **沉浸数字高清重绘与更新连接修复（v1.2.2 新增）**
   - 沉浸模式的大数字 / 目标 / 状态由 Pillow + FreeType 以 3× 超采样渲染后合成进表盘图层，边缘过渡更平滑，不再出现 Tk 直接栅格化造成的锯齿与轻微彩边；字体文件缺失时自动回退 Tk 原生文字。
   - 检查更新与下载安装包时，若系统代理连接失败或被 GitHub 限流（403/429），自动回退直连并在短时间内记住直连可用，解决“无法连接 GitHub”的误报；无代理用户不受影响。

8. **现代桌面体验 + 一键检查更新 + 自动清理日志**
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

| 读书模式 · 纯计时 | 站立倒计时（全屏） |
| --- | --- |
| ![读书模式](docs/screenshots/reading.png) | ![站立倒计时](docs/screenshots/countdown.png) |

| 久坐提醒（全屏） | 休息完成（全屏） |
| --- | --- |
| ![全屏提醒](docs/screenshots/alert.png) | ![休息完成](docs/screenshots/complete.png) |

> 更多设计说明、色板、组件与资源出处见 [`docs/DESIGN.md`](docs/DESIGN.md)。

### 沉浸模式怎么用

- **进入沉浸**：右上角「沉浸模式」或底部「点亮篝火」→ 无边框全屏只显示动态篝火与居中计时圆圈，没有其他面板元素。
- **其他界面**：普通主面板、全屏提醒、站立倒计时、完成页与副屏都只显示静态篝火画面。
- **退出**：按 `Esc` 停止动图并恢复原窗口；也可从托盘退出程序。
- 选择会写入配置，下次启动自动延续；若动图资源缺失，沉浸全屏退回静态篝火海报，不会崩溃或黑屏。

### 读书模式怎么用

- **开启**：顶部「读书模式」药丸、右下「检测与偏好 → 读书模式」开关或托盘右键「读书模式（纯计时）」，三处同步。
- **专心读**：此时只看分钟与秒，不再采样键鼠、音频、锁屏或视频信号；离开、锁屏、看视频都不会打断，也不会离开清零。
- **休息**：到阈值照常全屏提醒；站立阶段只做纯粹倒计时，可照常暂停 / 继续 / 重置。再次点击任一入口即可退出读书模式。

---

## 下载与安装（普通用户推荐）

1. 打开本仓库右侧或顶部的 **[Releases](https://github.com/LovelySimon/standup-reminder/releases/latest)** 页面；
2. 下载 **`StandUpReminder_Setup_v1.2.2.exe`**；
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
覆盖：配置读写、久坐/视频/站立状态机、**读书模式专项测试（锁屏 / 离屏仍纯计时、提醒与推迟到期、手动暂停恢复重置、站立不告警、模式平滑切换、持久化）**、日志轮转、更新校验（含代理失败自动直连回退）、以及沉浸模式配置、Blender 动图契约（96 帧 / 900×600 / 8s）、首尾循环无缝性、封面裁切、图标与毛玻璃不变量、沉浸文字超采样抗锯齿与字体缺失回退。共 **56 项**。

### 重新生成 Blender 篝火资产（可选）
```powershell
powershell -ExecutionPolicy Bypass -File tools\blender\rebuild_campfire.ps1
```
一键脚本会用 Blender 重建场景、保存 `.blend`、逐帧渲染并调用后期处理生成 `campfire_loop.webp` / `campfire_poster.png` / `campfire_dusk.png`（以及预览 GIF）。只重跑后期可加 `-PostOnly`；工作帧位于 `build/campfire/` 或 `.tmp/campfire/`，不会进入运行时包。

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
- **图标语言**：[Lucide Icons](https://lucide.dev/)（ISC）的圆角线性风格；实际 21 个图标由本项目在 `ui_kit.render_line_icon` 中用 Pillow 自绘。
- **3D 制作**：[Blender](https://www.blender.org/) 5.3.1 + Eevee；篝火、木柴、石圈、松林、帐篷、星空、余烬与动效均为本项目原创建模渲染。

完整色板、布局、动效与许可说明见 [`docs/DESIGN.md`](docs/DESIGN.md)。

---

## 目录结构

```text
standup-reminder/
├── main.py                     # 应用入口、单实例保护、后台采样与调度
├── version.py                  # 单一数据源版本号与 GitHub 发布元数据
├── updater.py                  # 内置检查更新、SHA-256 校验与一键下载升级
├── config.py                   # 配置/今日统计持久化、immersive_mode / reading_mode 与开机自启
├── win_monitor.py              # Win32 键鼠、锁屏、WASAPI 音频与多显示器检测
├── tracker.py                  # 久坐、看视频、读书纯计时、离开重置与站立倒计时状态机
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
