"""Lox Performance backend: power, GPU and CPU settings on the Steam Deck.

- Power limit, GPU clock, CPU governor and battery charge limit go through Valve's steamos-manager
  (session bus, called with busctl), which Bazzite's Deck image runs. It reads the Deck's limits from
  /usr/share/steamos-manager/devices/steam-deck.toml (3-15 W, GPU 200-1600 MHz), so nothing here can
  go past what Valve allows.
- SMT, active CPU threads and CPU boost are read from sysfs and changed by Lox's root helper
  /usr/libexec/lox/lox-cpu-control (pkexec, no password for the person at the computer).
  Bazzite switches PowerStation off on Valve hardware, so it isn't used.

A "profile" is a set of settings. Modes are named profiles; "apps" are per-program profiles that
apply automatically while that program runs (lox-performance --tray watches for them).
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Callable

SOM = ("--user", "com.steampowered.SteamOSManager1", "/com/steampowered/SteamOSManager1")
SOM_IF = "com.steampowered.SteamOSManager1."
CPU_HELPER = "/usr/libexec/lox/lox-cpu-control"

MODES = {
    "battery": "Battery saver",
    "balanced": "Balanced",
    "max": "Max performance",
    "custom": "Custom",
}
MODE_HELP = {
    "battery": "Lower power limit and no CPU boost. Longer battery life; fine for 2D games, video and older emulators.",
    "balanced": "The Deck's normal settings.",
    "max": "Full power limit, GPU locked at its highest clock, CPU boost on and the CPU kept at full speed. "
           "Within Valve's limits; uses more battery and runs warmer.",
    "custom": "Your own settings below.",
}
BATTERY_TDP = 7  # watts; the Deck's range is 3-15


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lox"


def state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "lox"


# ------------------------------------------------------------------ bus -----

class Bus:
    """Thin busctl wrapper. Tests replace it with a fake."""

    def get(self, target: tuple, iface: str, prop: str):
        bus, service, path = target
        out = self._run([bus, "--json=short", "get-property", service, path, iface, prop])
        return json.loads(out)["data"]

    def set(self, target: tuple, iface: str, prop: str, sig: str, value) -> None:
        bus, service, path = target
        if sig == "b":
            value = "true" if value else "false"
        self._run([bus, "set-property", service, path, iface, prop, sig, str(value)])

    @staticmethod
    def _run(args: list[str]) -> str:
        r = subprocess.run(["busctl", *args], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            raise BusError((r.stderr or r.stdout).strip() or f"busctl {' '.join(args)} failed")
        return r.stdout


class BusError(RuntimeError):
    pass


class Cpu:
    """SMT, active CPU threads and boost: read from sysfs, changed through the root helper."""

    def __init__(self, sysfs: Path = Path("/sys/devices/system/cpu"), run: Callable | None = None):
        self.sysfs = sysfs
        self._run = run or self._pkexec

    @staticmethod
    def _pkexec(args: list[str]) -> None:
        r = subprocess.run(["pkexec", CPU_HELPER, *args], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise BusError((r.stderr or r.stdout).strip() or f"lox-cpu-control {' '.join(args)} failed")

    def _read(self, rel: str) -> str:
        try:
            return (self.sysfs / rel).read_text().strip()
        except OSError:
            return ""

    def threads_total(self) -> int:
        return sum(1 for d in self.sysfs.glob("cpu[0-9]*") if d.name[3:].isdigit())

    def switchable(self) -> bool:
        return any((d / "online").exists() for d in self.sysfs.glob("cpu[0-9]*"))

    def threads_online(self) -> int:
        n = 0
        for part in self._read("online").split(","):
            if "-" in part:
                lo, hi = part.split("-")
                n += int(hi) - int(lo) + 1
            elif part.isdigit():
                n += 1
        return n

    def smt_supported(self) -> bool:
        return self._read("smt/control") in ("on", "off")

    def smt_on(self) -> bool:
        return self._read("smt/control") == "on"

    def _boost_files(self) -> list[Path]:
        f = self.sysfs / "cpufreq/boost"
        return [f] if f.exists() else sorted(self.sysfs.glob("cpufreq/policy*/boost"))

    def boost_supported(self) -> bool:
        return bool(self._boost_files())

    def boost_on(self) -> bool:
        files = self._boost_files()
        return bool(files) and all(f.read_text().strip() == "1" for f in files)

    def set(self, what: str, value) -> None:
        if isinstance(value, bool):
            value = "on" if value else "off"
        self._run([what, str(value)])


# ------------------------------------------------------------- hardware -----

@dataclass
class Caps:
    """What this device supports and its limits (read once from the services)."""
    tdp: bool = False
    tdp_min: int = 3
    tdp_max: int = 15
    gpu: bool = False
    gpu_min: int = 200
    gpu_max: int = 1600
    gpu_levels: list[str] = field(default_factory=list)
    governors: list[str] = field(default_factory=list)
    charge_limit: bool = False
    charge_min: int = 10
    cpu: bool = False    # CPU threads can be switched off
    cores: int = 0       # CPU threads
    smt: bool = False    # SMT can be switched
    boost: bool = False  # CPU boost can be switched
    errors: list[str] = field(default_factory=list)

    @property
    def supported(self) -> bool:
        return self.tdp or self.gpu or self.cpu


def read_caps(bus: Bus, cpu: Cpu) -> Caps:
    c = Caps()

    def som(iface, prop):
        return bus.get(SOM, SOM_IF + iface, prop)

    try:
        c.tdp_min, c.tdp_max = int(som("TdpLimit1", "TdpLimitMin")), int(som("TdpLimit1", "TdpLimitMax"))
        c.tdp = c.tdp_max > 0
    except (BusError, ValueError, KeyError) as e:
        c.errors.append(f"Power limit: {e}")
    try:
        c.gpu_levels = list(som("GpuPerformanceLevel1", "AvailableGpuPerformanceLevels"))
        c.gpu_min = int(som("GpuPerformanceLevel1", "ManualGpuClockMin"))
        c.gpu_max = int(som("GpuPerformanceLevel1", "ManualGpuClockMax"))
        c.gpu = "manual" in c.gpu_levels and c.gpu_max > 0
    except (BusError, ValueError, KeyError) as e:
        c.errors.append(f"GPU clock: {e}")
    try:
        c.governors = list(som("CpuScaling1", "AvailableCpuScalingGovernors"))
    except (BusError, KeyError) as e:
        c.errors.append(f"CPU governor: {e}")
    try:
        c.charge_min = int(som("BatteryChargeLimit1", "SuggestedMinimumLimit"))
        som("BatteryChargeLimit1", "MaxChargeLevel")
        c.charge_limit = True
    except (BusError, ValueError, KeyError):
        pass  # not every device has it; not an error worth showing
    c.cores = cpu.threads_total()
    c.cpu = c.cores > 1 and cpu.switchable()
    c.smt = cpu.smt_supported()
    c.boost = cpu.boost_supported()
    return c


@dataclass
class Live:
    """Current values, for the status line."""
    tdp: int | None = None
    gpu_level: str = ""
    gpu_mhz: int | None = None
    governor: str = ""
    boost: bool | None = None
    smt: bool | None = None
    cores: int | None = None
    charge_limit: int | None = None


def read_live(bus: Bus, caps: Caps, cpu: Cpu) -> Live:
    v = Live()

    def tryget(fn):
        try:
            return fn()
        except (BusError, ValueError, KeyError):
            return None

    if caps.tdp:
        v.tdp = tryget(lambda: int(bus.get(SOM, SOM_IF + "TdpLimit1", "TdpLimit")))
    if caps.gpu:
        v.gpu_level = tryget(lambda: bus.get(SOM, SOM_IF + "GpuPerformanceLevel1", "GpuPerformanceLevel")) or ""
        if v.gpu_level == "manual":
            v.gpu_mhz = tryget(lambda: int(bus.get(SOM, SOM_IF + "GpuPerformanceLevel1", "ManualGpuClock")))
    if caps.governors:
        v.governor = tryget(lambda: bus.get(SOM, SOM_IF + "CpuScaling1", "CpuScalingGovernor")) or ""
    if caps.charge_limit:
        v.charge_limit = tryget(lambda: int(bus.get(SOM, SOM_IF + "BatteryChargeLimit1", "MaxChargeLevel")))
    v.cores = cpu.threads_online() or None
    v.smt = cpu.smt_on() if caps.smt else None
    v.boost = cpu.boost_on() if caps.boost else None
    return v


# -------------------------------------------------------------- profiles -----

@dataclass
class Profile:
    """None means "the device's normal setting"."""
    tdp: int | None = None        # watts; None = the device maximum
    gpu_mhz: int | None = None    # None = automatic clock
    governor: str | None = None   # None = the governor the device started with
    boost: bool | None = None     # None = on
    smt: bool | None = None       # None = on
    cores: int | None = None      # active CPU threads; None = all

    @classmethod
    def from_dict(cls, d: dict | None) -> "Profile":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


def mode_profile(mode: str, caps: Caps, custom: Profile | None = None) -> Profile:
    if mode == "battery":
        return Profile(tdp=max(caps.tdp_min, min(BATTERY_TDP, caps.tdp_max)), boost=False)
    if mode == "max":
        return Profile(tdp=caps.tdp_max, gpu_mhz=caps.gpu_max if caps.gpu else None,
                       governor="performance" if "performance" in caps.governors else None, boost=True)
    if mode == "custom":
        return custom or Profile()
    return Profile()  # balanced


def apply(bus: Bus, caps: Caps, p: Profile, default_governor: str, cpu: Cpu) -> list[str]:
    """Apply a profile. Returns problems (empty when everything worked).
    CPU settings are only sent when they differ, so re-applying doesn't run the helper again."""
    problems: list[str] = []

    def step(what, fn):
        try:
            fn()
        except BusError as e:
            problems.append(f"{what}: {e}")

    smt = p.smt is not False or not caps.smt
    if caps.smt and cpu.smt_on() != smt:
        # SMT first: turning it back on brings the sibling threads online before the count is set.
        step("SMT", lambda: cpu.set("smt", smt))
    if caps.cpu:
        limit = caps.cores if smt else max(1, caps.cores // 2)
        threads = limit if p.cores is None else max(1, min(p.cores, limit))
        if cpu.threads_online() != threads:
            step("CPU threads", lambda: cpu.set("threads", threads))
    if caps.boost and cpu.boost_on() != (p.boost is not False):
        step("CPU boost", lambda: cpu.set("boost", p.boost is not False))
    if caps.tdp:
        tdp = caps.tdp_max if p.tdp is None else max(caps.tdp_min, min(p.tdp, caps.tdp_max))
        step("Power limit", lambda: bus.set(SOM, SOM_IF + "TdpLimit1", "TdpLimit", "u", tdp))
    if caps.gpu:
        if p.gpu_mhz is None:
            level = "auto" if "auto" in caps.gpu_levels else caps.gpu_levels[0]
            step("GPU", lambda: bus.set(SOM, SOM_IF + "GpuPerformanceLevel1", "GpuPerformanceLevel", "s", level))
        else:
            mhz = max(caps.gpu_min, min(p.gpu_mhz, caps.gpu_max))
            step("GPU", lambda: bus.set(SOM, SOM_IF + "GpuPerformanceLevel1", "GpuPerformanceLevel", "s", "manual"))
            step("GPU clock", lambda: bus.set(SOM, SOM_IF + "GpuPerformanceLevel1", "ManualGpuClock", "u", mhz))
    gov = p.governor or default_governor
    if gov and gov in caps.governors:
        step("CPU governor", lambda: bus.set(SOM, SOM_IF + "CpuScaling1", "CpuScalingGovernor", "s", gov))
    return problems


def set_charge_limit(bus: Bus, caps: Caps, percent: int | None) -> None:
    """None = charge to 100 %."""
    if not caps.charge_limit:
        return
    value = 100 if percent is None else max(caps.charge_min, min(int(percent), 100))
    bus.set(SOM, SOM_IF + "BatteryChargeLimit1", "MaxChargeLevel", "i", value)


def describe(p: Profile, caps: Caps) -> str:
    parts = [f"{caps.tdp_max if p.tdp is None else p.tdp} W"]
    parts.append("GPU auto" if p.gpu_mhz is None else f"GPU {p.gpu_mhz} MHz")
    if caps.cpu:
        limit = caps.cores if p.smt is not False else max(1, caps.cores // 2)
        threads = limit if p.cores is None else min(p.cores, limit)
        parts.append(f"{threads} CPU threads" + ("" if p.smt is not False else " (SMT off)"))
    if p.boost is False:
        parts.append("no boost")
    if p.governor:
        parts.append(p.governor)
    return " · ".join(parts)


# ---------------------------------------------------------------- config -----

@dataclass
class AppRule:
    name: str              # shown to the user
    match: str             # process name, e.g. "rpcs3" or "game.exe"
    mode: str = "max"      # battery | balanced | max | custom
    custom: Profile = field(default_factory=Profile)


@dataclass
class Config:
    mode: str = "balanced"
    custom: Profile = field(default_factory=Profile)
    apps: list[AppRule] = field(default_factory=list)
    charge_limit: int | None = None
    default_governor: str = ""   # recorded the first time, so Balanced can restore it

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or config_dir() / "performance.json"
        try:
            d = json.loads(path.read_text())
        except (OSError, ValueError):
            return cls()
        c = cls(mode=d.get("mode") if d.get("mode") in MODES else "balanced",
                custom=Profile.from_dict(d.get("custom")),
                charge_limit=d.get("charge_limit"),
                default_governor=d.get("default_governor") or "")
        for a in d.get("apps") or []:
            if a.get("match"):
                c.apps.append(AppRule(name=a.get("name") or a["match"], match=a["match"],
                                      mode=a.get("mode") if a.get("mode") in MODES else "max",
                                      custom=Profile.from_dict(a.get("custom"))))
        return c

    def save(self, path: Path | None = None) -> None:
        path = path or config_dir() / "performance.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2))
        tmp.replace(path)


# ------------------------------------------------------- running programs -----

def process_names(proc: Path = Path("/proc"), uid: int | None = None) -> set[str]:
    """Lower-case names of this user's running programs: the process name, the program file,
    and for Windows programs the .exe name (also without .exe)."""
    uid = os.getuid() if uid is None else uid
    names: set[str] = set()
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid:
                continue
            comm = (d / "comm").read_text().strip().lower()
            argv = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if comm:
            names.add(comm)
        for a in argv[:2]:
            base = a.decode(errors="replace").replace("\\", "/").rsplit("/", 1)[-1].lower()
            if base:
                names.add(base)
                if base.endswith(".exe"):
                    names.add(base[:-4])
    return names


def matching_rule(cfg: Config, running: set[str]) -> AppRule | None:
    for rule in cfg.apps:
        m = rule.match.strip().lower()
        if m and (m in running or (m.endswith(".exe") and m[:-4] in running)):
            return rule
    return None


def wanted(cfg: Config, caps: Caps, running: set[str]) -> tuple[Profile, str, AppRule | None]:
    """The profile that should be active now, its mode name, and the app rule that chose it (if any)."""
    rule = matching_rule(cfg, running)
    if rule:
        return mode_profile(rule.mode, caps, rule.custom), rule.mode, rule
    return mode_profile(cfg.mode, caps, cfg.custom), cfg.mode, None


def write_active(mode: str, rule: AppRule | None) -> None:
    try:
        d = state_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "performance-active.json").write_text(json.dumps({"mode": mode, "app": rule.name if rule else ""}))
    except OSError:
        pass


def read_active() -> dict:
    try:
        return json.loads((state_dir() / "performance-active.json").read_text())
    except (OSError, ValueError):
        return {}
