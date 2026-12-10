"""Lox Updater backend: Proton versions, GPU/driver detection, system image.

No GUI code here, so it can be tested on its own. Paths can be redirected with
environment variables for tests: LOX_TEST_HOME, LOX_TEST_SYSFS.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

GE_REPO = "GloriousEggroll/proton-ge-custom"
USER_AGENT = "lox-updater"
Progress = Callable[[str, float], None]  # (message, fraction 0..1 or -1 for unknown)


# ------------------------------------------------------------------ paths ----

def home() -> Path:
    return Path(os.environ.get("LOX_TEST_HOME") or Path.home())


def data_home() -> Path:
    env = os.environ.get("XDG_DATA_HOME")
    return Path(env) if env and not os.environ.get("LOX_TEST_HOME") else home() / ".local/share"


def config_home() -> Path:
    env = os.environ.get("XDG_CONFIG_HOME")
    return Path(env) if env and not os.environ.get("LOX_TEST_HOME") else home() / ".config"


def steam_compat() -> Path:
    """Where umu-launcher (and Steam) look for Proton builds."""
    return data_home() / "Steam" / "compatibilitytools.d"


def umu_compat() -> Path:
    return data_home() / "umu" / "compatibilitytools"


def user_conf() -> Path:
    return config_home() / "lox" / "lox.conf"


def prefixes_dir() -> Path:
    return data_home() / "lox" / "prefixes"


# ----------------------------------------------------------------- config ----

def _read_conf(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in path.read_text(errors="replace").splitlines():
            m = re.match(r"^\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)=(.*)$", line)
            if m:
                out[m.group(1)] = m.group(2).strip().strip("\"'")
    except OSError:
        pass
    return out


def effective_config() -> dict[str, str]:
    conf: dict[str, str] = {}
    for p in (Path("/usr/share/lox/lox.conf"), Path("/etc/lox/lox.conf"), user_conf()):
        conf.update(_read_conf(p))
    return conf


def set_user_setting(key: str, value: str) -> None:
    """Set KEY=value in ~/.config/lox/lox.conf, keeping everything else."""
    path = user_conf()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text().splitlines() if path.exists() else [
        "# Lox user settings (written by Lox Updater; you can edit this file too)."]
    new = f'{key}="{value}"'
    for i, line in enumerate(lines):
        if re.match(rf"^\s*(?:export\s+)?{key}=", line):
            lines[i] = new
            break
    else:
        lines.append(new)
    path.write_text("\n".join(lines) + "\n")


# ----------------------------------------------------------------- Proton ----

def version_key(name: str) -> tuple:
    """Natural sort key: GE-Proton9-27 < GE-Proton10-3 < GE-Proton11-17-x86_64."""
    return tuple(int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name))


@dataclass
class ProtonBuild:
    name: str
    path: Path
    kind: str  # "GE-Proton", "UMU-Proton", "other"
    newest_of_kind: bool = False
    pinned_by: list[str] = field(default_factory=list)
    running: bool = False

    @property
    def removable(self) -> bool:
        return not (self.newest_of_kind or self.pinned_by or self.running)


def _kind(name: str) -> str:
    if name.startswith("GE-Proton"):
        return "GE-Proton"
    if name.startswith("UMU-Proton"):
        return "UMU-Proton"
    return "other"


def _pins() -> list[tuple[str, str]]:
    """(LOX_PROTON value, who pins it) from global and per-app settings."""
    pins = []
    v = effective_config().get("LOX_PROTON", "")
    if v:
        pins.append((v, "default"))
    if prefixes_dir().is_dir():
        for conf in prefixes_dir().glob("*/.lox/app.conf"):
            v = _read_conf(conf).get("LOX_PROTON", "")
            if v:
                pins.append((v, conf.parent.parent.name))
    return pins


def _running_paths() -> list[str]:
    """Executable paths and command lines of the user's running processes."""
    out = []
    proc = Path("/proc")
    if not proc.is_dir():
        return out
    for p in proc.iterdir():
        if not p.name.isdigit():
            continue
        try:
            out.append(os.readlink(p / "exe"))
        except OSError:
            pass
        try:
            out.append((p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"))
        except OSError:
            pass
    return out


def installed_protons() -> list[ProtonBuild]:
    builds: list[ProtonBuild] = []
    for base in (steam_compat(), umu_compat()):
        if not base.is_dir():
            continue
        for d in base.iterdir():
            if d.is_dir() and (d / "proton").exists():
                builds.append(ProtonBuild(d.name, d, _kind(d.name)))
    # Grouped by kind (GE-Proton, UMU-Proton, others), newest first within each group.
    builds.sort(key=lambda b: version_key(b.name), reverse=True)
    builds.sort(key=lambda b: ("GE-Proton", "UMU-Proton", "other").index(b.kind))

    seen: set[str] = set()
    for b in builds:  # newest first
        if b.kind != "other" and b.kind not in seen:
            b.newest_of_kind = True
            seen.add(b.kind)
    pins = _pins()
    running = _running_paths()
    for b in builds:
        for value, who in pins:
            if value in (b.name, str(b.path)) or value.rstrip("/") == str(b.path):
                b.pinned_by.append(who)
        b.running = any(str(b.path) + "/" in r for r in running)
    return builds


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def remove_proton(build: ProtonBuild) -> None:
    if not build.removable:
        raise RuntimeError(f"{build.name} is in use and can't be removed")
    shutil.rmtree(build.path)


def removable_old_versions() -> list[ProtonBuild]:
    return [b for b in installed_protons() if b.kind != "other" and b.removable]


@dataclass
class Release:
    tag: str
    published: str
    tarball_url: str
    tarball_name: str
    tarball_size: int
    checksum_url: str


def _github(path: str) -> object:
    req = urllib.request.Request(f"https://api.github.com{path}",
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _release_from_json(rel: dict) -> Release | None:
    tar = digest = None
    for a in rel.get("assets", []):
        n = a["name"]
        if "aarch64" in n:
            continue
        if n.endswith(("tar.gz", "tar.xz")) and n.startswith("GE-Proton"):
            tar = a
        elif n.endswith("sha512sum"):
            digest = a
    if not tar or not digest:
        return None
    return Release(rel["tag_name"], rel.get("published_at", "")[:10], tar["browser_download_url"],
                   tar["name"], tar["size"], digest["browser_download_url"])


def ge_releases(count: int = 15) -> list[Release]:
    data = _github(f"/repos/{GE_REPO}/releases?per_page={count}")
    return [r for r in (_release_from_json(x) for x in data if not x.get("prerelease")) if r]  # type: ignore[union-attr]


def latest_ge() -> Release | None:
    r = _release_from_json(_github(f"/repos/{GE_REPO}/releases/latest"))  # type: ignore[arg-type]
    return r


def is_installed(release: Release) -> bool:
    stem = re.sub(r"\.tar\.(gz|xz)$", "", release.tarball_name)
    return any(b.name in (stem, release.tag) for b in installed_protons())


def _download(url: str, dest: Path, progress: Progress, label: str, size: int = 0) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = size or int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            progress(f"{label}: {human_size(done)} of {human_size(total) if total else '?'}",
                     done / total if total else -1)


def install_release(release: Release, progress: Progress) -> Path:
    """Download, verify (SHA-512) and install a GE-Proton release into Steam's compatibilitytools.d."""
    target_root = steam_compat()
    target_root.mkdir(parents=True, exist_ok=True)
    cache = home() / ".cache" / "lox"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        tmpdir = Path(tmp)
        tarball = tmpdir / release.tarball_name
        sumfile = tmpdir / "sum"
        _download(release.checksum_url, sumfile, lambda *_: None, "checksum")
        _download(release.tarball_url, tarball, progress, f"Downloading {release.tag}", release.tarball_size)

        progress("Verifying download…", -1)
        expected = sumfile.read_text().split()[0].lower()
        h = hashlib.sha512()
        with open(tarball, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
        if h.hexdigest() != expected:
            raise RuntimeError("Checksum mismatch: the download is corrupt or was tampered with. Nothing was installed.")

        progress("Unpacking…", -1)
        # Unpack next to the destination (same filesystem), then move into place in one step.
        with tempfile.TemporaryDirectory(dir=target_root, prefix=".lox-unpack-") as unpack:
            with tarfile.open(tarball) as tf:
                tf.extractall(unpack, filter="data")
            tops = [p for p in Path(unpack).iterdir() if p.is_dir()]
            if len(tops) != 1 or not (tops[0] / "proton").exists():
                raise RuntimeError("Unexpected archive layout; nothing was installed.")
            dest = target_root / tops[0].name
            if dest.exists():
                return dest
            tops[0].rename(dest)
    progress(f"Installed {dest.name}", 1.0)
    return dest


def system_wine_version() -> str:
    try:
        return subprocess.run(["wine", "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "not installed"


# -------------------------------------------------------------------- GPU ----

VENDORS = {"10de": "NVIDIA", "1002": "AMD", "8086": "Intel", "1af4": "Virtual (virtio)",
           "15ad": "Virtual (VMware)", "1414": "Virtual (Hyper-V)", "80ee": "Virtual (VirtualBox)", "1234": "Virtual (QEMU)"}


@dataclass
class Gpu:
    address: str
    vendor_id: str
    device_id: str
    driver: str
    boot_vga: bool
    name: str = ""

    @property
    def vendor(self) -> str:
        return VENDORS.get(self.vendor_id, f"vendor {self.vendor_id}")

    @property
    def is_nvidia(self) -> bool:
        return self.vendor_id == "10de"

    @property
    def nvidia_open_supported(self) -> bool:
        """NVIDIA's open kernel modules need Turing (GTX 16 / RTX 20) or newer.
        Heuristic: Turing and newer chips use PCI device ids 0x1E00 and up."""
        return self.is_nvidia and int(self.device_id, 16) >= 0x1E00

    @property
    def label(self) -> str:
        return self.name or f"{self.vendor} GPU [{self.vendor_id}:{self.device_id}]"


def _sysfs() -> Path:
    return Path(os.environ.get("LOX_TEST_SYSFS") or "/sys")


def detect_gpus() -> list[Gpu]:
    gpus = []
    base = _sysfs() / "bus/pci/devices"
    if not base.is_dir():
        return gpus
    for dev in sorted(base.iterdir()):
        try:
            cls = (dev / "class").read_text().strip()
        except OSError:
            continue
        if not cls.startswith("0x03"):  # display controller
            continue
        rd = lambda n: (dev / n).read_text().strip() if (dev / n).exists() else ""  # noqa: E731
        drv = os.path.basename(os.readlink(dev / "driver")) if (dev / "driver").exists() else "none"
        gpus.append(Gpu(dev.name, rd("vendor").removeprefix("0x"), rd("device").removeprefix("0x"),
                        drv, rd("boot_vga") == "1"))
    if shutil.which("lspci"):
        for g in gpus:
            try:
                out = subprocess.run(["lspci", "-s", g.address], capture_output=True, text=True, timeout=5).stdout
                g.name = out.split(": ", 1)[1].strip() if ": " in out else ""
            except (OSError, subprocess.TimeoutExpired):
                pass
    return gpus


# ---------------------------------------------------------- system image ----

@dataclass
class ImageStatus:
    booted_ref: str = ""
    booted_version: str = ""
    staged_ref: str = ""
    rollback_available: bool = False
    base_image: str = ""
    error: str = ""

    @property
    def image_name(self) -> str:
        """'lox' or 'lox-nvidia' (or whatever image is booted)."""
        ref = self.booted_ref.split("://")[-1]
        name = ref.split("/")[-1]
        return name.split("@")[0].split(":")[0]

    @property
    def registry_path(self) -> str:
        ref = self.booted_ref.split("://")[-1]
        return ref.rsplit("/", 1)[0] if "/" in ref else ""

    @property
    def tag(self) -> str:
        ref = self.booted_ref.split("://")[-1].split("/")[-1]
        return ref.split(":", 1)[1] if ":" in ref and "@" not in ref else "latest"

    @property
    def frozen(self) -> bool:
        return "@sha256:" in self.base_image


def parse_bootc_status(data: dict) -> ImageStatus:
    st = ImageStatus()
    s = data.get("status", {})
    booted = (s.get("booted") or {}).get("image") or {}
    st.booted_ref = ((booted.get("image") or {}).get("image")) or ""
    st.booted_version = booted.get("version") or booted.get("timestamp") or ""
    staged = (s.get("staged") or {}).get("image") or {}
    st.staged_ref = ((staged.get("image") or {}).get("image")) or ""
    st.rollback_available = bool(s.get("rollback"))
    return st


def parse_rpm_ostree_status(data: dict) -> ImageStatus:
    st = ImageStatus()
    deps = data.get("deployments", [])
    for d in deps:
        if d.get("booted"):
            st.booted_ref = d.get("container-image-reference", "")
            st.booted_version = d.get("version", "")
        elif d.get("staged"):
            st.staged_ref = d.get("container-image-reference", "")
    st.rollback_available = any(not d.get("booted") and not d.get("staged") for d in deps)
    return st


def image_status() -> ImageStatus:
    st = ImageStatus(error="bootc/rpm-ostree not available")
    for cmd, parse in ((["bootc", "status", "--json"], parse_bootc_status),
                       (["rpm-ostree", "status", "--json"], parse_rpm_ostree_status)):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if r.returncode == 0 and r.stdout.strip():
                st = parse(json.loads(r.stdout))
                break
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            continue
    st.base_image = _read_conf(Path("/usr/share/lox/image-info")).get("BASE_IMAGE", "")
    return st


@dataclass
class DriverAdvice:
    recommended_image: str  # "lox" or "lox-nvidia"
    summary: str
    details: list[str]
    hybrid: bool


def driver_advice(gpus: list[Gpu], current_image: str) -> DriverAdvice:
    nvidia = [g for g in gpus if g.is_nvidia]
    real = [g for g in gpus if not g.vendor.startswith("Virtual")]
    hybrid = len(real) >= 2
    details: list[str] = []
    if nvidia and all(g.nvidia_open_supported for g in nvidia):
        rec = "lox-nvidia"
        summary = "NVIDIA graphics found: the lox-nvidia edition (NVIDIA driver built in) is right for this PC."
    elif nvidia:
        rec = "lox"
        summary = ("This NVIDIA card is older than GTX 16 / RTX 20. lox-nvidia's driver doesn't support it, "
                   "so Lox uses the built-in open-source driver (nouveau). Games will be slower than on Windows.")
    else:
        rec = "lox"
        summary = "AMD/Intel graphics: drivers are built into Lox (Mesa). Nothing to install."
    if hybrid:
        details.append("Hybrid graphics (two GPUs) detected. Games and Windows apps run on the power-saving GPU by "
                       "default; right-click a program → Windows app (Lox) → \"Run on dedicated GPU\", or set "
                       "LOX_DGPU=1 in its App settings.")
    if not real:
        details.append("Only a virtual GPU was found (this is a virtual machine). Real graphics drivers don't apply.")
        rec = current_image or "lox"
    if current_image and current_image not in ("lox", "lox-nvidia"):
        details.append(f"This PC is running '{current_image}', not a Lox image.")
    return DriverAdvice(rec, summary, details, hybrid)


def switch_command(status: ImageStatus, target: str) -> list[str]:
    registry = status.registry_path or "ghcr.io/joshymicmac"
    return ["pkexec", "bootc", "switch", f"{registry}/{target}:{status.tag}"]


UPDATE_COMMAND = ["pkexec", "bootc", "upgrade"]
ROLLBACK_COMMAND = ["pkexec", "bootc", "rollback"]
REBOOT_COMMAND = ["systemctl", "reboot"]
