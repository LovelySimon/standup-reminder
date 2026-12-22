# 久坐提醒助手 (StandUp Reminder)

一款轻量、优雅、真正懂「看视频也算久坐」的 Windows 后台久坐监控与站立倒计时工具。

> **立即下载安装（Windows 10 / 11 64 位，免装 Python）**：
> 前往 [Releases 最新版本页面](https://github.com/LovelySimon/standup-reminder/releases/latest) 下载 **`StandUpReminder_Setup_v1.0.0.exe`**，双击即可按中文向导一键安装使用！

---

## 核心特性

1. **后台无感监控真实电脑操控**
   - 常驻 Windows 右下角系统托盘，关闭主窗自动最小化到托盘；实测后台 CPU 占用仅约 **`0.03%`**。
   - 基于 Windows 原生 `GetLastInputInfo` 监控活跃度，**不记录任何键盘内容、零联网上报**，纯本地保护隐私。
   - 自动识别锁屏、屏保与离开状态：离开电脑超过 **2 分钟**（可自定义）自动视为已起身休息，清零久坐计时。

2. **精准识别“正在看视频”（不动键鼠也计入久坐）**
   - 通过 **Windows WASAPI 逐进程音频检测 + 全屏视频窗口检测 + 静音片段缓冲**，即使看 B 站、YouTube、长视频或网课全程不碰鼠标键盘，也能准确计入连续久坐时间。
   - 默认过滤常见纯音乐播放器（网易云音乐、QQ 音乐、Spotify、酷狗等），避免离开座位放歌误判；也可在设置中一键切换为“所有声音视为活跃”。

3. **满 40 分钟大屏醒目提醒 + 站立倒计时**
   - 操控电脑 + 观看视频累计满 **40 分钟**（可自由调节），在所有显示器弹出高对比度氛围全屏提醒，并展示本次操控/看视频时长构成与护眼拉伸建议。
   - 点击 **「我站起来了」**（或按 `Enter` / `空格`）立即进入超大字号精密表盘倒计时，站在几米外也一眼看清。
   - 一键切换 **1 分钟 / 2 分钟 / 3 分钟 / 5 分钟** 或 **+1 分钟**，支持「稍后 5 分钟提醒」与可选「提前回座动键鼠自动暂停倒计时」。

4. **现代深色桌面体验 + 内置一键检查更新 + 自动清理日志**
   - Windows 10/11 原生深色标题栏 + 3x 超采样抗锯齿天文台表盘 + 药丸滑动开关与步进器，所有规则修改即时自动保存。
   - 内置 GitHub Releases **自动检查更新与一键下载覆盖升级**（带 SHA-256 完整性校验），无需手动去网页找安装包。
   - 完整记录运行轨迹与异常堆栈（`%LOCALAPPDATA%\StandUpReminder\logs\standup.log`），单文件 1 MB 自动轮转、总空间默认上限 **5 MB** / 保留 **7 天**，定时自动清理，绝不堆积垃圾。

---

## 下载与安装（普通用户推荐）

1. 打开本仓库右侧或顶部的 **[Releases](https://github.com/LovelySimon/standup-reminder/releases/latest)** 页面；
2. 下载 **`StandUpReminder_Setup_v1.0.0.exe`**（约 14 MB）；
3. 双击运行安装向导，可勾选创建桌面快捷方式与开机自动启动；
4. 随时可在 Windows「设置 → 应用」或开始菜单标准卸载。

---

## 源码运行与自行打包（开发者）

### 环境要求
- Windows 10 / 11 (64-bit)
- Python 3.10+（推荐 3.11），依赖 `Pillow`（用于高精抗锯齿图标与表盘渲染）：
  ```powershell
  pip install pillow
  ```

### 从源码启动
```powershell
# 正常启动（打开主控面板）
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

### 一键重新构建 Windows 安装包
版本号统一在 [version.py](version.py) 中维护，只需修改 `APP_VERSION` 后运行构建脚本，应用内显示、安装向导与输出文件名会自动同步：
```powershell
pip install pyinstaller
winget install --id JRSoftware.InnoSetup -e
powershell -ExecutionPolicy Bypass -File build_installer.ps1
```
打包完成后安装包会生成在 `release/StandUpReminder_Setup_v<版本号>.exe`。

---

## 目录结构

```text
standup-reminder/
├── main.py                # 应用入口、单实例保护、后台采样与调度
├── version.py             # 单一数据源版本号与 GitHub 发布元数据
├── updater.py             # 内置检查更新、SHA-256 校验与一键下载升级
├── config.py              # 配置/今日统计持久化与 Windows 开机自启
├── win_monitor.py         # Win32 键鼠、锁屏、WASAPI 音频与多显示器检测
├── tracker.py             # 久坐、看视频、离开重置与站立倒计时状态机
├── ui_kit.py              # Pillow 超采样渲染引擎与现代桌面控件库
├── dashboard.py           # 主控面板与即时生效设置界面
├── overlay.py             # 多屏氛围感全屏提醒与超大字号倒计时覆盖层
├── tray.py                # 原生 Win32 系统托盘图标与右键菜单
├── logger.py              # 轮转日志、全局异常捕获与空间/过期定时清理
├── assets/app_icon.ico    # 多分辨率超采样应用与托盘图标
├── installer.iss          # Inno Setup 6 安装向导配置脚本
├── build_installer.ps1    # 一键构建 exe + Setup 安装包脚本
└── tests/                 # 核心状态机与日志清理单元测试
```

## License

[MIT License](LICENSE)
