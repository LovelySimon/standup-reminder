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
from version import APP_VERSION, RELEASES_API_URL, RELEASES_PAGE_URL

log = get_logger("updater")

_SHA256_RE = re.compile(r"sha-?256[^0-9a-fA-F]{0,12}([0-9a-fA-F]{64})", re.IGNORECASE)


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


def check_for_update(
    current_version: str = APP_VERSION,
    api_url: str = RELEASES_API_URL,
    timeout: float = 8.0,
) -> UpdateCheckResult:
    """请求 GitHub Releases 最新版本信息并判断是否需要升级。"""
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StandUpReminder/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        release = parse_release_payload(payload)
        has_upd = is_newer_version(release.version, current_version)
        log.info(
            "检查更新完成: current=%s, latest=%s, has_update=%s",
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
        msg = f"GitHub 接口返回 HTTP {exc.code}"
        log.warning("检查更新失败: %s", msg)
        return UpdateCheckResult(ok=False, has_update=False, current_version=current_version, error=msg)
    except Exception as exc:
        msg = f"网络连接失败 ({type(exc).__name__})"
        log.warning("检查更新失败: %s - %s", msg, exc)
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
    """拉起新版 Inno Setup 安装程序进行平滑覆盖升级。"""
    log.info("启动新版安装程序: %s", installer_path)
    subprocess.Popen([str(installer_path)], close_fds=True)
