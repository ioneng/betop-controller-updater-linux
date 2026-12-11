"""Native Linux client for BEITONG's firmware update servers (api.betopfun.com & game.cdn.betophall.com)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES
from cryptography.hazmat.primitives.ciphers import Cipher, modes

from .catalog import MatchedHardware, ModelSpec

API_ENDPOINT = "https://api.betopfun.com/pcPublic.php"
DES_KEY = b"Betop(@Y"
SIGN_SALT = "lztvBKSI2SK)dm3Sf94rk5R04bGYfR2EavQIFmA"
DEFAULT_CACHE_DIR = pathlib.Path.home() / ".cache" / "betop-fw-updater"

ProgressCb = Callable[[str, int], None]


@dataclass(frozen=True)
class RemotePackageInfo:
    appid: str
    update_app_ver: str
    app_ver: str
    download_url: str
    size_mb: int
    changelog: str
    uptime: int


@dataclass(frozen=True)
class LocalFirmwareInfo:
    model_code: str
    target_kind: str  # "gamepad" or "dongle"
    version_str: str
    version_tuple: tuple[int, int, int]
    bin_path: pathlib.Path
    changelog: str = ""


def parse_version_str(ver: str) -> tuple[int, int, int]:
    """Parse version strings like '1.1.0' or '1.0.3' into (major, minor, patch)."""
    parts = [p.strip() for p in ver.strip().split(".") if p.strip()]
    nums: list[int] = []
    for p in parts[:3]:
        try:
            nums.append(int(p))
        except ValueError:
            nums.append(0)
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def encrypt_token(plaintext: str) -> str:
    """Replicate BEITONG's DES-CBC (key=iv='Betop(@Y') + double-base64 token encoding."""
    raw = plaintext.encode("utf-8")
    pad = 8 - (len(raw) % 8)
    raw += bytes([pad]) * pad
    enc = Cipher(TripleDES(DES_KEY * 3), modes.CBC(DES_KEY)).encryptor()
    ct = enc.update(raw) + enc.finalize()
    return base64.b64encode(base64.b64encode(ct)).decode("ascii")


def decrypt_response(body: str) -> str:
    """Decrypt BEITONG's DES-CBC response body (handles single- or double-base64)."""
    raw = base64.b64decode(body.strip())
    candidate = raw
    try:
        raw2 = base64.b64decode(raw, validate=True)
        if raw2 and len(raw2) % 8 == 0:
            candidate = raw2
    except Exception:
        pass
    dec = Cipher(TripleDES(DES_KEY * 3), modes.CBC(DES_KEY)).decryptor()
    out = dec.update(candidate) + dec.finalize()
    pad = out[-1]
    if 1 <= pad <= 8 and out[-pad:] == bytes([pad]) * pad:
        out = out[:-pad]
    return out.decode("utf-8", errors="replace")


def build_signed_url(act: str, appid: str, payload: str, ts: Optional[int] = None) -> str:
    ts_str = str(int(time.time()) if ts is None else ts)
    tok = encrypt_token(payload)
    sign = hashlib.md5(f"{act}{appid}{ts_str}1{tok}{SIGN_SALT}".encode("utf-8")).hexdigest()
    return (
        f"{API_ENDPOINT}?act={act}&ts={ts_str}&appid={appid}"
        f"&nettype=1&token={tok}&sign={sign}&debug=1"
    )


def _default_activate_payload() -> str:
    return "3||10.0.19045||WIN10||127.0.0.1||2991||1252||linux||32||||||00-11-22-33-44-55||zh-cn||||||"


def query_remote_package(appid: str, timeout: float = 15.0) -> RemotePackageInfo:
    """Query BEITONG's pcPublic.php activate API for the latest update archive URL."""
    url = build_signed_url("activate", appid, _default_activate_payload())
    req = urllib.request.Request(url, headers={"User-Agent": "BetopGameCenter/2.7"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw_body = resp.read().decode("utf-8", errors="replace")
    decoded = decrypt_response(raw_body)
    data = json.loads(decoded)
    if str(data.get("code")) != "1":
        raise RuntimeError(f"BEITONG API returned error for {appid}: {data.get('msg') or data}")
    upd = (data.get("data") or {}).get("update") or {}
    dl_url = str(upd.get("updateurl") or "").strip()
    if not dl_url:
        raise RuntimeError(f"BEITONG API returned no updateurl for {appid}")
    try:
        size_mb = int(str(upd.get("size") or "0").strip() or "0")
    except ValueError:
        size_mb = 0
    try:
        uptime = int(str(upd.get("uptime") or "0").strip() or "0")
    except ValueError:
        uptime = 0
    return RemotePackageInfo(
        appid=appid,
        update_app_ver=str(upd.get("updateappver") or "").strip(),
        app_ver=str(upd.get("appver") or "").strip(),
        download_url=dl_url,
        size_mb=size_mb,
        changelog=str(upd.get("msg") or "").strip(),
        uptime=uptime,
    )


def check_remote_packages(timeout: float = 15.0) -> dict[str, RemotePackageInfo]:
    """Check both the base resources pack (pc_joyu_resources) and latest client patch (pc_joyu)."""
    return {
        "pc_joyu_resources": query_remote_package("pc_joyu_resources", timeout=timeout),
        "pc_joyu": query_remote_package("pc_joyu", timeout=timeout),
    }


def _find_extractor() -> tuple[str, str]:
    for tool in ("unrar", "7z", "bsdtar"):
        found = shutil.which(tool)
        if found:
            return tool, found
    raise RuntimeError("No RAR extractor found. Please install 'unrar', '7z' (p7zip), or 'bsdtar'.")


def _extract_fw_from_archive(archive_path: pathlib.Path, target_fw_dir: pathlib.Path) -> int:
    """Extract only firmware files (*/update/fw/* or update/fw/*) from a BEITONG .rar/.zip archive."""
    tool_name, tool_bin = _find_extractor()
    target_fw_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="betop_fw_extract_") as tmp:
        tmp_path = pathlib.Path(tmp)
        if tool_name == "unrar":
            # BEITONG archives store firmware under pak/update/fw/* (or update/fw/*).
            for pattern in ("*/update/fw/*", "update/fw/*"):
                subprocess.run(
                    [tool_bin, "e", "-o+", "-y", str(archive_path), pattern, str(tmp_path) + "/"],
                    capture_output=True,
                    text=True,
                )
        elif tool_name == "7z":
            for pattern in ("*/update/fw/*", "update/fw/*"):
                subprocess.run(
                    [tool_bin, "e", "-y", f"-o{tmp_path}", str(archive_path), pattern],
                    capture_output=True,
                    text=True,
                )
        else:  # bsdtar
            subprocess.run([tool_bin, "-xf", str(archive_path), "-C", str(tmp_path)], capture_output=True, text=True)

        copied = 0
        for root, _, files in os.walk(tmp_path):
            root_path = pathlib.Path(root)
            for fname in files:
                lower = fname.lower()
                if lower.endswith((".bin", ".dat", ".txt")):
                    shutil.copy2(root_path / fname, target_fw_dir / fname)
                    copied += 1
        return copied


def _download_file(
    url: str,
    dest: pathlib.Path,
    label: str,
    progress_cb: Optional[ProgressCb] = None,
    timeout: float = 45.0,
    max_retries: int = 15,
) -> None:
    """Download a file with automatic HTTP Range resume and retry on slow/flaky CDNs."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_suffix(dest.suffix + ".part")

    total_expected: Optional[int] = None
    last_pct = -1

    for attempt in range(max_retries):
        existing = tmp_dest.stat().st_size if tmp_dest.exists() else 0
        if total_expected is not None and existing >= total_expected > 0:
            break

        headers = {"User-Agent": "BetopGameCenter/2.7"}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"

        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status == 206:
                    content_range = resp.headers.get("Content-Range", "")
                    if "/" in content_range:
                        try:
                            total_expected = int(content_range.rsplit("/", 1)[1])
                        except ValueError:
                            pass
                    mode = "ab"
                    done = existing
                else:
                    cl = int(resp.headers.get("Content-Length") or "0")
                    if cl > 0:
                        total_expected = cl
                    mode = "wb"
                    done = 0

                with tmp_dest.open(mode) as out:
                    while True:
                        chunk = resp.read(128 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if total_expected and total_expected > 0:
                            pct = min(99, int(done * 100 / total_expected))
                            if pct != last_pct:
                                last_pct = pct
                                if progress_cb:
                                    mb_done = done / (1024 * 1024)
                                    mb_tot = total_expected / (1024 * 1024)
                                    progress_cb(
                                        f"Downloading {label}: {mb_done:.1f} / {mb_tot:.1f} MB",
                                        pct,
                                    )

            if total_expected is None or done >= total_expected:
                tmp_dest.replace(dest)
                return
        except Exception as exc:
            if attempt + 1 >= max_retries:
                raise RuntimeError(f"Download of {label} failed after {max_retries} attempts: {exc}") from exc
            if progress_cb:
                cur_mb = (tmp_dest.stat().st_size / (1024 * 1024)) if tmp_dest.exists() else 0.0
                progress_cb(
                    f"Connection stalled at {cur_mb:.1f} MB, resuming ({attempt + 2}/{max_retries})...",
                    max(0, last_pct),
                )
            time.sleep(min(5.0, 1.0 + attempt * 0.5))

    if tmp_dest.exists():
        tmp_dest.replace(dest)


class FirmwareRepository:
    """Manages cached BEITONG firmware files synced from BEITONG's CDN."""

    def __init__(self, cache_dir: pathlib.Path = DEFAULT_CACHE_DIR, extra_fw_dir: Optional[pathlib.Path] = None):
        self.cache_dir = cache_dir
        self.fw_dir = cache_dir / "fw"
        self.archives_dir = cache_dir / "archives"
        self.manifest_path = cache_dir / "manifest.json"
        self.extra_fw_dir = extra_fw_dir

    def load_manifest(self) -> dict:
        if self.manifest_path.exists():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"packages": {}}

    def save_manifest(self, manifest: dict) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    def sync_from_server(
        self,
        force: bool = False,
        include_base_resources: bool = False,
        progress_cb: Optional[ProgressCb] = None,
    ) -> dict[str, RemotePackageInfo]:
        """Query BEITONG servers and download/extract updated firmware archives when newer."""
        if progress_cb:
            progress_cb("Querying BEITONG update servers (api.betopfun.com)...", 5)
        remote = check_remote_packages()
        manifest = self.load_manifest()
        cached_pkgs = manifest.setdefault("packages", {})

        # pc_joyu (PcUpdate*.rar) carries the full update/fw/ bundle; pc_joyu_resources is optional UI assets.
        order = ["pc_joyu_resources", "pc_joyu"] if include_base_resources else ["pc_joyu"]
        for appid in order:
            pkg = remote[appid]
            prev = cached_pkgs.get(appid) or {}
            already_synced = (
                not force
                and prev.get("update_app_ver") == pkg.update_app_ver
                and prev.get("download_url") == pkg.download_url
                and self.fw_dir.exists()
                and any(self.fw_dir.glob("*.bin"))
            )
            if already_synced:
                if progress_cb:
                    progress_cb(f"{appid} already up to date (ver {pkg.update_app_ver})", 100)
                continue

            filename = pathlib.Path(pkg.download_url).name or f"{appid}.rar"
            archive_path = self.archives_dir / filename
            # Reuse already-downloaded archive when URL & version match unless force=True
            if force or not archive_path.exists() or prev.get("download_url") != pkg.download_url:
                _download_file(pkg.download_url, archive_path, filename, progress_cb=progress_cb)

            if progress_cb:
                progress_cb(f"Extracting firmware files from {filename}...", 95)
            extracted = _extract_fw_from_archive(archive_path, self.fw_dir)
            if progress_cb:
                progress_cb(f"Extracted {extracted} firmware files from {filename}.", 98)
            cached_pkgs[appid] = {
                "update_app_ver": pkg.update_app_ver,
                "app_ver": pkg.app_ver,
                "download_url": pkg.download_url,
                "size_mb": pkg.size_mb,
                "changelog": pkg.changelog,
                "extracted_fw_files": extracted,
                "synced_at": int(time.time()),
            }
            self.save_manifest(manifest)

        if progress_cb:
            progress_cb("Firmware cache synced with BEITONG servers.", 100)
        return remote

    def _find_file(self, filename: str) -> Optional[pathlib.Path]:
        search_dirs: list[pathlib.Path] = []
        if self.extra_fw_dir:
            search_dirs.append(self.extra_fw_dir)
        search_dirs.append(self.fw_dir)
        target_lower = filename.lower()
        for d in search_dirs:
            if not d.exists():
                continue
            direct = d / filename
            if direct.exists():
                return direct
            # Case-insensitive fallback (e.g. KP20eb_gamepad.bin vs KP20EB_gamepad.bin)
            for child in d.iterdir():
                if child.name.lower() == target_lower:
                    return child
        return None

    def get_firmware_for_model(self, model: ModelSpec, target_kind: str) -> Optional[LocalFirmwareInfo]:
        fw_name = model.dongle_fw if target_kind == "dongle" else model.gamepad_fw
        ver_name = model.dongle_ver_file if target_kind == "dongle" else model.gamepad_ver_file
        if not fw_name or not ver_name:
            return None

        bin_path = self._find_file(fw_name)
        if not bin_path:
            return None

        ver_path = self._find_file(ver_name)
        ver_str = ver_path.read_text(encoding="utf-8", errors="ignore").strip() if ver_path else "unknown"
        changelog_path = self._find_file(model.changelog_file)
        changelog = (
            changelog_path.read_text(encoding="utf-8", errors="ignore").strip()
            if changelog_path
            else ""
        )
        return LocalFirmwareInfo(
            model_code=model.code,
            target_kind=target_kind,
            version_str=ver_str,
            version_tuple=parse_version_str(ver_str),
            bin_path=bin_path,
            changelog=changelog,
        )

    def get_firmware_for_hardware(self, hw: MatchedHardware) -> Optional[LocalFirmwareInfo]:
        return self.get_firmware_for_model(hw.model, hw.target_kind)
