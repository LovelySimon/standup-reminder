"""单一数据源版本与发布元数据配置（应用内显示、检查更新、打包脚本均从此读取）。"""

APP_VERSION = "1.1.0"
GITHUB_REPO = "LovelySimon/standup-reminder"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
