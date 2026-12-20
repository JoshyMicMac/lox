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
import time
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
    path = Path(env) if env and not os.environ.get("LOX_TEST_HOME") else home() / ".local/share"
    # /home is a link to /var/home; running programs report the real path.
    return path.resolve()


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
            if value == b.name or (value.startswith("/") and Path(value).resolve() == b.path):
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
    # Newer releases ship the same build twice: GE-ProtonX-Y-x86_64 and GE-ProtonX-Y.
    # Prefer the -x86_64 one like umu does, and only use a checksum of the same name.
    assets = {a["name"]: a for a in rel.get("assets", [])}
    tar = digest = None
    for stem in (f"{rel['tag_name']}-x86_64", rel["tag_name"]):
        tar = assets.get(f"{stem}.tar.gz") or assets.get(f"{stem}.tar.xz")
        digest = assets.get(f"{stem}.sha512sum")
        if tar and digest:
            break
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
    return any(b.name.removesuffix("-x86_64") == release.tag for b in installed_protons())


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
            st.booted_version = d.get("version") or ""
            if not st.booted_version and d.get("timestamp"):
                st.booted_version = "built " + time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(d["timestamp"]))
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


EDITIONS = ("lox", "lox-nvidia", "lox-deck")


def is_steam_deck(dmi: Path = Path("/sys/devices/virtual/dmi/id")) -> bool:
    """Steam Deck LCD (Jupiter) or OLED (Galileo)."""
    try:
        return ((dmi / "sys_vendor").read_text().strip() == "Valve"
                and (dmi / "board_name").read_text().strip() in ("Jupiter", "Galileo"))
    except OSError:
        return False


@dataclass
class DriverAdvice:
    recommended_image: str  # "lox", "lox-nvidia" or "lox-deck"
    summary: str
    details: list[str]
    hybrid: bool


def driver_advice(gpus: list[Gpu], current_image: str, steam_deck: bool | None = None) -> DriverAdvice:
    if steam_deck is None:
        steam_deck = is_steam_deck()
    if steam_deck:
        return DriverAdvice("lox-deck", "Steam Deck: the lox-deck edition has the Deck's own drivers, fan control, "
                            "firmware updates and Lox Performance (power modes).", [], False)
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
    if current_image and current_image not in EDITIONS:
        details.append(f"This PC is running '{current_image}', not a Lox image.")
    return DriverAdvice(rec, summary, details, hybrid)


def switch_command(status: ImageStatus, target: str) -> list[str]:
    registry = status.registry_path or "ghcr.io/joshymicmac"
    return ["pkexec", "bootc", "switch", f"{registry}/{target}:{status.tag}"]


UPDATE_COMMAND = ["pkexec", "bootc", "upgrade"]
ROLLBACK_COMMAND = ["pkexec", "bootc", "rollback"]
REBOOT_COMMAND = ["systemctl", "reboot"]


# ------------------------------------------------------------ Windows apps ----
# "Apps & features" for Lox: every prefix is one installed Windows app (or game).

HIDDEN_PROGRAMS = re.compile(r"^(Wine |Microsoft Visual C\+\+|Microsoft \.NET|Microsoft XNA|DirectX|PhysX)", re.I)


def _slug(text: str) -> str:
    """Same slug rule as lox-menu-sync (menu entry file names)."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "app"


def _reg_unescape(s: str) -> str:
    def rep(m: re.Match) -> str:
        t = m.group(1)
        if t[0] == "x" and len(t) > 1:
            return chr(int(t[1:], 16))
        return {"n": "\n", "t": "\t", "0": "\0"}.get(t, t)
    return re.sub(r"\\(x[0-9a-fA-F]{1,4}|.)", rep, s)


def read_uninstall_entries(prefix: Path) -> list[dict]:
    """Programs registered under ...\\CurrentVersion\\Uninstall in the prefix's registry."""
    entries: list[dict] = []
    for reg in ("system.reg", "user.reg"):
        path = prefix / reg
        if not path.is_file():
            continue
        current: str | None = None
        vals: dict[str, str] = {}

        def flush() -> None:
            if current and vals.get("DisplayName") and vals.get("SystemComponent") != "1":
                entries.append({"id": current.rsplit("\\", 1)[-1], **vals})

        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("["):
                flush()
                m = re.match(r"^\[(.+?)\](?:\s+\d+)?\s*$", line)
                key = m.group(1).replace("\\\\", "\\") if m else ""
                current = key if re.search(r"\\currentversion\\uninstall\\[^\\]+$", key, re.I) else None
                vals = {}
            elif current and line.startswith('"'):
                m = re.match(r'^"((?:[^"\\]|\\.)*)"=(?:(?:str\(\w+\):)?"((?:[^"\\]|\\.)*)"|dword:([0-9a-fA-F]{8}))\s*$', line)
                if m:
                    vals[_reg_unescape(m.group(1))] = (_reg_unescape(m.group(2)) if m.group(2) is not None
                                                       else str(int(m.group(3), 16)))
        flush()
    seen, out = set(), []
    for e in entries:
        if e["DisplayName"] not in seen:
            seen.add(e["DisplayName"])
            out.append(e)
    return out


def split_win_args(args: str) -> list[str]:
    out, cur, quoted, have = [], [], False, False
    for ch in args:
        if ch == '"':
            quoted, have = not quoted, True
        elif ch.isspace() and not quoted:
            if cur or have:
                out.append("".join(cur))
            cur, have = [], False
        else:
            cur.append(ch)
    if cur or have:
        out.append("".join(cur))
    return out


def _resolve_ci(root: Path, parts: list[str]) -> Path | None:
    cur = root
    for part in parts:
        if not part:
            continue
        nxt = cur / part
        if not nxt.exists():
            try:
                nxt = next(c for c in cur.iterdir() if c.name.lower() == part.lower())
            except (OSError, StopIteration):
                return None
        cur = nxt
    return cur


@dataclass
class WinApp:
    key: str
    path: Path
    programs: list[dict]
    menu: list[tuple[str, Path, str]]  # (name, .desktop file, icon)
    last_used: float
    runner: str
    program: str = ""  # the .exe started last, for apps without an installer
    program_icon: str = ""

    @property
    def title(self) -> str:
        main = [p for p in self.programs if not HIDDEN_PROGRAMS.match(p["DisplayName"])]
        if main:
            return main[0]["DisplayName"]
        if self.menu:
            return self.menu[0][0]
        return Path(self.program).stem or self.key

    @property
    def main_programs(self) -> list[dict]:
        return [p for p in self.programs if not HIDDEN_PROGRAMS.match(p["DisplayName"]) and p.get("UninstallString")]

    @property
    def icon(self) -> str:
        return (self.menu[0][2] if self.menu else self.program_icon) or "application-x-ms-dos-executable"


def apps_dir() -> Path:
    return data_home() / "applications"


def _menu_entries(key: str) -> list[tuple[str, Path, str]]:
    out = []
    for f in sorted(apps_dir().glob(f"lox-{_slug(key)}-*.desktop")):
        vals = {}
        for line in f.read_text(errors="replace").splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                vals.setdefault(k.strip(), v.strip())
        out.append((vals.get("Name", f.stem), f, vals.get("Icon", "")))
    return out


def _program_icon(exe: str) -> str:
    """The program's own icon (extracted once, then reused by lox-menu-sync)."""
    try:
        r = subprocess.run(["/usr/libexec/lox/lox-menu-sync", "--icon", exe], capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def list_apps() -> list[WinApp]:
    apps = []
    if not prefixes_dir().is_dir():
        return apps
    default_runner = effective_config().get("LOX_RUNNER", "proton")
    logs = data_home() / "lox" / "logs"
    for p in prefixes_dir().iterdir():
        if not p.is_dir():
            continue
        log = logs / f"{p.name}.log"
        last = max((x.stat().st_mtime for x in (log, p) if x.exists()), default=0.0)
        runner = _read_conf(p / ".lox" / "app.conf").get("LOX_RUNNER", default_runner)
        app = WinApp(p.name, p, read_uninstall_entries(p), _menu_entries(p.name), last, runner)
        try:
            app.program = (p / ".lox" / "program").read_text(errors="replace").strip()
        except OSError:
            pass
        if app.program and not app.menu:
            app.program_icon = _program_icon(app.program)
        apps.append(app)
    apps.sort(key=lambda a: a.title.lower())
    return apps


def uninstall_command(app: WinApp, program: dict) -> list[str]:
    """lox-run command that runs a program's own uninstaller inside its prefix."""
    args = split_win_args(program.get("UninstallString", ""))
    if not args:
        raise RuntimeError(f"{program.get('DisplayName')} has no uninstaller")
    exe, rest = args[0], args[1:]
    if Path(exe.replace("\\", "/")).name.lower() in ("msiexec", "msiexec.exe"):
        exe = "msiexec"
        # MSI packages register "/I{GUID}", which opens a change/repair dialog. /x uninstalls.
        # /qb: only a progress bar. Wine's full dialog says "Install" while uninstalling.
        rest = [re.sub(r"^/i(?=\{|$)", "/x", a, flags=re.I) for a in rest] + ["/qb"]
    else:
        m = re.match(r"^([A-Za-z]):[\\/](.*)$", exe)
        if m and m.group(1).lower() == "c":
            unix = _resolve_ci(app.path / "drive_c", re.split(r"[\\/]+", m.group(2)))
            if unix is not None:
                exe = str(unix)
    return ["lox-run", "--prefix", app.key, "--cmd", "--", exe, *rest]


def remove_app(app: WinApp) -> None:
    """Delete the whole prefix plus its menu entries, icons and log."""
    for icon in [m[2] for m in app.menu] + [app.program_icon]:
        if icon and Path(icon).is_file() and Path(icon).resolve().parent == data_home() / "lox" / "icons":
            Path(icon).unlink(missing_ok=True)
    for _name, desktop, _icon in app.menu:
        desktop.unlink(missing_ok=True)
    (data_home() / "lox" / "logs" / f"{app.key}.log").unlink(missing_ok=True)
    shutil.rmtree(app.path)
