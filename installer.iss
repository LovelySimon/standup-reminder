#define MyAppName "久坐提醒助手"
#define MyAppEnName "StandUpReminder"
#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif
#define MyAppPublisher "StandUp Reminder"
#define MyAppExeName "StandUpReminder.exe"

[Setup]
AppId={{8E9D4F21-7C3B-4A6A-B8E1-95D42E61A207}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppEnName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=release
OutputBaseFilename=StandUpReminder_Setup_v{#MyAppVersion}
SetupIconFile=assets\app_icon.ico
UninstallDisplayIcon={app}\app_icon.ico
UninstallDisplayName={#MyAppName}
ChangesAssociations=yes
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
AppMutex=Local\StandUpReminderSingletonMutex
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupWindowTitle=安装 - {#MyAppName} {#MyAppVersion}
WelcomeLabel1=欢迎使用 {#MyAppName} 安装向导
WelcomeLabel2=即将安装 {#MyAppName} {#MyAppVersion} 到你的电脑。%n%n核心功能：%n• 后台无感监控键鼠操控与观看视频时间%n• 连续久坐满 40 分钟全屏醒目提醒站立%n• 支持 1 / 2 / 3 / 5 分钟超大字号站立倒计时%n• 自动轮转并定时清理运行日志，低 CPU 与内存占用
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonCancel=取消
ButtonInstall=立即安装(&I)
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&R)...
WizardSelectDir=选择安装位置
SelectDirLabel3=安装程序将把 {#MyAppName} 安装到以下文件夹：
SelectDirBrowseLabel=若要继续，请点击“下一步”；若要更换安装目录，请点击“浏览”。
WizardSelectTasks=选择附加任务
SelectTasksDesc=请勾选安装后希望启用的快捷方式与自启动选项：
WizardReady=准备安装
ReadyLabel1=安装程序已准备好将 {#MyAppName} 安装到你的电脑。
WizardInstalling=正在安装
InstallingLabel=正在安装 {#MyAppName}，请稍候...
FinishedHeadingLabel={#MyAppName} 安装完成
FinishedLabelNoIcons=安装程序已将 {#MyAppName} 安装到你的电脑。
FinishedLabel=安装程序已将 {#MyAppName} 安装到你的电脑。你可以通过桌面或开始菜单快捷方式随时启动。
ClickFinish=点击“完成”退出安装向导。

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式:"
Name: "autostart"; Description: "开机自动启动（静默驻留右下角系统托盘）"; GroupDescription: "启动选项:"; Flags: unchecked

[Files]
Source: "dist\StandUpReminder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "assets\app_icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\app_icon.ico"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\app_icon.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "StandUpReminder"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "StandUpReminder"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent
