"""内置版本检查与一键下载升级模块（零第三方依赖，基于 GitHub Releases API + SHA-256 校验）。"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from logger import get_logger
from version import APP_VERSION, GITHUB_REPO, RELEASES_API_URL, RELEASES_PAGE_URL

log = get_logger("updater")

_SHA256_RE = re.compile(r"sha-?256.{0,60}?([0-9a-fA-F]{64})", re.IGNORECASE | re.DOTALL)
_TAG_URL_RE = re.compile(r"/releases/tag/([^/?#]+)")
_EXE_HREF_RE = re.compile(r'(/[^"\'\s<>]+/releases/download/[^"\'\s<>]+\.exe)', re.IGNORECASE)

# 某些 Windows 代理会劫持 HTTPS 后在 TLS 握手阶段直接断开（代理仍监听端口，但无法访问
# GitHub）。urllib 默认会一直走系统代理，因此这里提供一次直连回退，并在短时间内记住结果，
# 避免同一轮检查/下载的后续请求重复等待代理超时。仅对已配置代理的情况回退，不影响无代理用户。
_DIRECT_FALLBACK_SECONDS = 300.0
_direct_preferred_until = 0.0
_direct_lock = threading.Lock()
_direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _has_configured_proxy() -> bool:
    try:
        proxies = urllib.request.getproxies()
        return any(bool(proxies.get(key)) for key in ("http", "https"))
    except Exception:
        return False


def _reset_direct_preference() -> None:
    """测试或网络恢复后清除直连优先标记。"""
    global _direct_preferred_until
    with _direct_lock:
        _direct_preferred_until = 0.0


def _open_url(req: urllib.request.Request, timeout: float):
    """打开只读 HTTP(S) 请求；系统代理失败时自动直连重试。

    GitHub 的更新检查与安装包下载只使用 GET。只要系统配置了代理，代理连接/TLS 失败
    或代理出口被 GitHub 限流（403/429）时都会尝试直连；若直连也失败，仍保留第一次的
    原始异常。无代理用户不会额外发请求。
    """
    global _direct_preferred_until
    now = time.monotonic()
    proxy_configured = _has_configured_proxy()
    with _direct_lock:
        prefer_direct = _direct_preferred_until > now

    first_error: Exception | None = None
    if prefer_direct:
        for attempt in range(2):
            try:
                return _direct_opener.open(req, timeout=timeout)
            except urllib.error.HTTPError as exc:
                first_error = first_error or exc
                if exc.code not in (403, 429):
                    raise
                break
            except Exception as exc:
                first_error = first_error or exc
                if attempt == 0:
                    time.sleep(0.15)
        with _direct_lock:
            _direct_preferred_until = 0.0

    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if not (proxy_configured and exc.code in (403, 429)):
            raise
        first_error = first_error or exc
    except Exception as first_exc:
        if not _has_configured_proxy():
            raise
        first_error = first_error or first_exc

    if not proxy_configured or first_error is None:
        if first_error is not None:
            raise first_error
        raise RuntimeError("GitHub 请求未得到响应")

    log.warning("GitHub 连接经系统代理失败，尝试直连: %s", first_error)
    for attempt in range(2):
        try:
            resp = _direct_opener.open(req, timeout=timeout)
            break
        except Exception as exc:
            if attempt == 0:
                time.sleep(0.15)
                continue
            log.warning("GitHub 直连回退也失败: %s", exc)
            raise first_error
    else:  # pragma: no cover - 循环内已 return/raise
        raise first_error
    with _direct_lock:
        _direct_preferred_until = time.monotonic() + _DIRECT_FALLBACK_SECONDS
    log.info("GitHub 直连可用，后续请求优先直连并在 %.0f 秒后重新探测代理", _DIRECT_FALLBACK_SECONDS)
    return resp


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
    m = _SHA256_RE.search(release_body or "")
    return m.group(1).lower() if m else ""


def parse_release_payload(data: dict) -> ReleaseInfo:
    tag = str(data.get("tag_name") or "").strip()
    version = tag.lstrip("vV") or "0.0.0"
    title = str(data.get("name") or tag or f"v{version}").strip()
    body = str(data.get("body") or "").strip()
    html_url = str(data.get("html_url") or RELEASES_PAGE_URL).strip()

    assets = data.get("assets") or []
    chosen: dict | None = None
    for a in assets:
        name = str(a.get("name") or "")
        if name.lower().endswith(".exe") and "setup" in name.lower():
            chosen = a
            break
    if chosen is None:
        for a in assets:
            name = str(a.get("name") or "")
            if name.lower().endswith(".exe"):
                chosen = a
                break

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
) -> ReleaseInfo:
    """优先走 github.com/releases/latest 网页跳转，完全绕开 api.github.com 60次/小时 403 限流。"""
    headers = {"User-Agent": f"StandUpReminder/{current_version}"}
    req = urllib.request.Request(releases_page_url, headers=headers)
    with _open_url(req, timeout) as resp:
        final_url = resp.geturl()
        page_html = resp.read().decode("utf-8", errors="ignore")

    m_tag = _TAG_URL_RE.search(final_url)
    if not m_tag:
        raise ValueError(f"无法从跳转地址解析版本号: {final_url}")

    tag = m_tag.group(1).strip()
    version = tag.lstrip("vV") or "0.0.0"

    m_sha = _SHA256_RE.search(page_html)
    expected_sha256 = m_sha.group(1).lower() if m_sha else ""

    # 从 expanded_assets 获取真实 .exe 附件路径（同样无 API 限流）
    download_url = ""
    asset_name = ""
    expanded_url = f"https://github.com/{GITHUB_REPO}/releases/expanded_assets/{tag}"
    try:
        req_assets = urllib.request.Request(expanded_url, headers=headers)
        with _open_url(req_assets, timeout) as resp_assets:
            assets_html = resp_assets.read().decode("utf-8", errors="ignore")
        links = _EXE_HREF_RE.findall(assets_html)
        chosen_href = ""
        for href in links:
            if "setup" in href.lower():
                chosen_href = href
                break
        if not chosen_href and links:
            chosen_href = links[0]
        if chosen_href:
            download_url = f"https://github.com{chosen_href}"
            asset_name = Path(chosen_href).name
    except Exception as exc:
        log.warning("解析 expanded_assets 失败，回退默认安装包命名: %s", exc)

    if not download_url:
        asset_name = f"StandUpReminder_Setup_v{version}.exe"
        download_url = f"https://github.com/{GITHUB_REPO}/releases/download/{tag}/{asset_name}"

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
) -> ReleaseInfo:
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StandUpReminder/{current_version}",
        },
    )
    with _open_url(req, timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return parse_release_payload(payload)


def check_for_update(
    current_version: str = APP_VERSION,
    api_url: str = RELEASES_API_URL,
    releases_page_url: str = RELEASES_PAGE_URL,
    timeout: float = 10.0,
) -> UpdateCheckResult:
    """优先使用无 403 限流的网页跳转检查更新，失败时自动回退 GitHub REST API。"""
    last_err = ""

    # 通道 1：github.com/releases/latest 跳转（不受共享 IP 60次/小时 API 403 限流影响）
    try:
        release = _check_via_web_redirect(current_version, releases_page_url, timeout)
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
        release = _check_via_api(current_version, api_url, timeout)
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
        raise ValueError("该版本未包含可下载的 Windows 安装包")

    target_dir = dest_dir or (Path(tempfile.gettempdir()) / "StandUpReminder_Update")
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(release.asset_name or f"StandUpReminder_Setup_v{release.version}.exe").name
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
        with _open_url(req, timeout) as resp:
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
    """拉起新版 Inno Setup 安装程序进行平滑覆盖升级。"""
    log.info("启动新版安装程序: %s", installer_path)
    subprocess.Popen([str(installer_path)], close_fds=True)
