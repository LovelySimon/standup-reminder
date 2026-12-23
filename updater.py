"""内置版本检查与一键下载升级模块（零第三方依赖，基于 GitHub Releases API + SHA-256 校验）。"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from logger import get_logger
from platform_support import (
    IS_MACOS,
    PLATFORM_NAME,
    default_release_asset_name,
    open_path,
    pick_release_asset,
)
from version import APP_VERSION, GITHUB_REPO, RELEASES_API_URL, RELEASES_PAGE_URL

log = get_logger("updater")

_SHA256_RE = re.compile(r"sha-?256.{0,60}?([0-9a-fA-F]{64})", re.IGNORECASE | re.DOTALL)
_TAG_URL_RE = re.compile(r"/releases/tag/([^/?#]+)")
_ASSET_HREF_RE = re.compile(r'(/[^"\'\s<>]+/releases/download/[^"\'\s<>]+)', re.IGNORECASE)


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    title: str
    notes: str
    html_url: str
    asset_name: str
    download_url: str
    asset_size: int
    expected_sha256: str


@dataclass(frozen=True)
class UpdateCheckResult:
    ok: bool
    has_update: bool
    current_version: str
    release: ReleaseInfo | None = None
    error: str = ""


def parse_version(ver: str) -> tuple[int, ...]:
    """将 'v1.2.3' / '1.2.3-beta' 规范化为可比较的整数元组。"""
    cleaned = (ver or "").strip().lstrip("vV")
    core = re.split(r"[-+\s]", cleaned, maxsplit=1)[0]
    nums = [int(p) for p in re.findall(r"\d+", core)]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    a = list(parse_version(latest))
    b = list(parse_version(current))
    max_len = max(len(a), len(b))
    a.extend([0] * (max_len - len(a)))
    b.extend([0] * (max_len - len(b)))
    return tuple(a) > tuple(b)


def _extract_sha256(asset: dict, release_body: str) -> str:
    digest = str(asset.get("digest") or "").strip()
    if digest.lower().startswith("sha256:"):
        cand = digest.split(":", 1)[1].strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", cand):
            return cand
    body = release_body or ""
    matches = list(_SHA256_RE.finditer(body))
    if not matches:
        return ""
    distinct = {m.group(1).lower() for m in matches}
    if len(distinct) == 1:
        return next(iter(distinct))

    # 正文同时列出多个平台/架构的 SHA-256 时，只接受明确属于所选资源的哈希，
    # 避免把 Windows 安装包的哈希套到 macOS 安装包上导致更新校验必然失败。
    asset_name = str(asset.get("name") or "").strip().lower()
    if not asset_name:
        return ""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        lower_line = line.lower()
        name_pos = lower_line.find(asset_name)
        if name_pos < 0:
            continue
        # 优先取文件名之后、同一行出现的哈希
        match = _SHA256_RE.search(line[name_pos + len(asset_name) :])
        if match:
            return match.group(1).lower()
        if _SHA256_RE.search(line):
            # 文件名之前出现哈希（可能属于前一个资源），无法安全归属
            return ""
        # 常见写法：文件名一行，下一行紧跟该资源的 SHA-256；
        # 遇到另一个安装包文件名时必须先停止，不能把对方的哈希当成当前资源的。
        checked = 0
        for next_line in lines[index + 1 :]:
            if not next_line.strip():
                continue
            checked += 1
            if checked > 3:
                break
            next_lower = next_line.lower()
            if any(ext in next_lower for ext in (".exe", ".dmg", ".zip", ".pkg", ".tar.gz")):
                break
            match = _SHA256_RE.search(next_line)
            if match:
                return match.group(1).lower()
    return ""


def parse_release_payload(
    data: dict,
    platform_key: str | None = None,
    arch: str | None = None,
) -> ReleaseInfo:
    tag = str(data.get("tag_name") or "").strip()
    version = tag.lstrip("vV") or "0.0.0"
    title = str(data.get("name") or tag or f"v{version}").strip()
    body = str(data.get("body") or "").strip()
    html_url = str(data.get("html_url") or RELEASES_PAGE_URL).strip()

    assets = data.get("assets") or []
    chosen = pick_release_asset(assets, platform_key, arch=arch)

    asset_name = str(chosen.get("name") or "") if chosen else ""
    download_url = str(chosen.get("browser_download_url") or "") if chosen else ""
    asset_size = int(chosen.get("size") or 0) if chosen else 0
    expected_sha256 = _extract_sha256(chosen or {}, body)

    return ReleaseInfo(
        version=version,
        tag_name=tag or f"v{version}",
        title=title,
        notes=body,
        html_url=html_url,
        asset_name=asset_name,
        download_url=download_url,
        asset_size=asset_size,
        expected_sha256=expected_sha256,
    )


def _check_via_web_redirect(
    current_version: str,
    releases_page_url: str,
    timeout: float,
    platform_key: str | None = None,
    arch: str | None = None,
) -> ReleaseInfo:
    """优先走 github.com/releases/latest 网页跳转，完全绕开 api.github.com 60次/小时 403 限流。"""
    headers = {"User-Agent": f"StandUpReminder/{current_version}"}
    req = urllib.request.Request(releases_page_url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        page_html = resp.read().decode("utf-8", errors="ignore")

    m_tag = _TAG_URL_RE.search(final_url)
    if not m_tag:
        raise ValueError(f"无法从跳转地址解析版本号: {final_url}")

    tag = m_tag.group(1).strip()
    version = tag.lstrip("vV") or "0.0.0"

    # 从 expanded_assets 获取真实附件路径（同样无 API 限流），按当前平台/架构筛选
    download_url = ""
    asset_name = ""
    assets: list[dict] = []
    expanded_url = f"https://github.com/{GITHUB_REPO}/releases/expanded_assets/{tag}"
    try:
        req_assets = urllib.request.Request(expanded_url, headers=headers)
        with urllib.request.urlopen(req_assets, timeout=timeout) as resp_assets:
            assets_html = resp_assets.read().decode("utf-8", errors="ignore")
        links = _ASSET_HREF_RE.findall(assets_html)
        assets = [
            {
                "name": Path(href).name,
                "browser_download_url": f"https://github.com{href}",
                "size": 0,
            }
            for href in links
        ]
        chosen = pick_release_asset(assets, platform_key, arch=arch)
        if chosen:
            download_url = str(chosen.get("browser_download_url") or "")
            asset_name = str(chosen.get("name") or "")
    except Exception as exc:
        log.warning("解析 expanded_assets 失败，回退默认安装包命名: %s", exc)

    if not download_url and not assets:
        fallback_name = default_release_asset_name(version, platform_key, arch)
        if fallback_name:
            asset_name = fallback_name
            download_url = f"https://github.com/{GITHUB_REPO}/releases/download/{tag}/{asset_name}"

    expected_sha256 = _extract_sha256({"name": asset_name}, page_html)

    return ReleaseInfo(
        version=version,
        tag_name=tag,
        title=f"久坐提醒助手 {tag}",
        notes="",
        html_url=final_url,
        asset_name=asset_name,
        download_url=download_url,
        asset_size=0,
        expected_sha256=expected_sha256,
    )


def _check_via_api(
    current_version: str,
    api_url: str,
    timeout: float,
    platform_key: str | None = None,
    arch: str | None = None,
) -> ReleaseInfo:
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StandUpReminder/{current_version}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return parse_release_payload(payload, platform_key=platform_key, arch=arch)


def check_for_update(
    current_version: str = APP_VERSION,
    api_url: str = RELEASES_API_URL,
    releases_page_url: str = RELEASES_PAGE_URL,
    timeout: float = 10.0,
    platform_key: str | None = None,
    arch: str | None = None,
) -> UpdateCheckResult:
    """优先使用无 403 限流的网页跳转检查更新，失败时自动回退 GitHub REST API。"""
    last_err = ""

    # 通道 1：github.com/releases/latest 跳转（不受共享 IP 60次/小时 API 403 限流影响）
    try:
        release = _check_via_web_redirect(
            current_version, releases_page_url, timeout, platform_key=platform_key, arch=arch
        )
        has_upd = is_newer_version(release.version, current_version)
        log.info(
            "检查更新完成(web): current=%s, latest=%s, has_update=%s",
            current_version,
            release.version,
            has_upd,
        )
        return UpdateCheckResult(
            ok=True,
            has_update=has_upd,
            current_version=current_version,
            release=release,
        )
    except Exception as exc:
        last_err = f"网页检查失败 ({type(exc).__name__})"
        log.warning("网页跳转检查更新失败，尝试回退 API: %s", exc)

    # 通道 2：GitHub REST API 兜底
    try:
        release = _check_via_api(
            current_version, api_url, timeout, platform_key=platform_key, arch=arch
        )
        has_upd = is_newer_version(release.version, current_version)
        log.info(
            "检查更新完成(api): current=%s, latest=%s, has_update=%s",
            current_version,
            release.version,
            has_upd,
        )
        return UpdateCheckResult(
            ok=True,
            has_update=has_upd,
            current_version=current_version,
            release=release,
        )
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            msg = "GitHub 访问受限，请稍后再试"
        else:
            msg = f"HTTP {exc.code}"
        log.warning("检查更新 API 失败: HTTP %s (%s)", exc.code, last_err)
        return UpdateCheckResult(ok=False, has_update=False, current_version=current_version, error=msg)
    except Exception as exc:
        msg = "无法连接 GitHub，请检查网络"
        log.warning("检查更新 API 失败: %s (%s)", exc, last_err)
        return UpdateCheckResult(ok=False, has_update=False, current_version=current_version, error=msg)


def verify_sha256(file_path: Path, expected_hex: str) -> bool:
    if not expected_hex:
        return True
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(128 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower() == expected_hex.strip().lower()


def download_installer(
    release: ReleaseInfo,
    on_progress: Callable[[int, int], None] | None = None,
    dest_dir: Path | None = None,
    timeout: float = 20.0,
) -> Path:
    """下载新版安装程序到临时目录并执行 SHA-256 完整性校验。"""
    if not release.download_url:
        raise ValueError(f"该版本未包含可下载的 {PLATFORM_NAME} 安装包")

    target_dir = dest_dir or (Path(tempfile.gettempdir()) / "StandUpReminder_Update")
    target_dir.mkdir(parents=True, exist_ok=True)
    default_name = default_release_asset_name(release.version)
    safe_name = Path(release.asset_name or default_name).name
    final_path = target_dir / safe_name
    part_path = target_dir / f"{safe_name}.part"

    req = urllib.request.Request(
        release.download_url,
        headers={"User-Agent": f"StandUpReminder/{APP_VERSION}"},
    )
    log.info("开始下载更新安装包: %s -> %s", release.download_url, final_path)
    downloaded = 0
    total = release.asset_size

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_len = resp.headers.get("Content-Length")
            if content_len and content_len.isdigit():
                total = int(content_len)
            with part_path.open("wb") as out:
                while True:
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if on_progress:
                        on_progress(downloaded, total)

        if release.expected_sha256 and not verify_sha256(part_path, release.expected_sha256):
            part_path.unlink(missing_ok=True)
            raise ValueError("下载文件 SHA-256 校验未通过，已中止安装")

        part_path.replace(final_path)
        log.info("更新安装包下载并校验成功: %s (%d bytes)", final_path, downloaded)
        return final_path
    except Exception:
        part_path.unlink(missing_ok=True)
        raise


def launch_installer(installer_path: Path) -> None:
    """Windows 拉起 Inno Setup；macOS 用系统默认程序打开 DMG / PKG / ZIP 更新包。"""
    log.info("启动新版安装程序: %s", installer_path)
    if IS_MACOS:
        open_path(installer_path)
    else:
        subprocess.Popen([str(installer_path)], close_fds=True)
