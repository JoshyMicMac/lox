#!/usr/bin/env python3
"""Tests for Lox Performance's backend (no Steam Deck needed: the D-Bus services are faked)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "system_files/usr/lib/lox/performance"))
from lox_performance import backend as b  # noqa: E402

HELPER = Path(__file__).resolve().parent.parent / "system_files/usr/libexec/lox/lox-cpu-control"

FAILED = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)


class FakeCpuSysfs:
    """A Steam Deck-like /sys/devices/system/cpu (4 cores, 8 threads; thread N+4 is N's sibling).
    Changes go through the real lox-cpu-control script; afterwards the 'kernel' part (SMT taking
    sibling threads off, the 'online' summary) is simulated here."""

    def __init__(self, root: Path, smt=True):
        self.root = root
        for n in range(8):
            (root / f"cpu{n}").mkdir(parents=True)
            if n:
                (root / f"cpu{n}/online").write_text("1\n")
        (root / "smt").mkdir()
        (root / "smt/control").write_text("on\n" if smt else "notsupported\n")
        (root / "cpufreq").mkdir()
        (root / "cpufreq/boost").write_text("1\n")
        self.calls = []
        self.kernel()

    def run(self, args):
        self.calls.append(args)
        env = dict(os.environ, LOX_CPU_SYSFS=self.root.as_posix())
        bash = shutil.which("bash", path=os.pathsep.join(
            [r"C:\Program Files\Git\usr\bin", r"C:\Program Files\Git\bin", os.environ.get("PATH", "")]))
        r = subprocess.run([bash, HELPER.as_posix(), *args], env=env, capture_output=True, text=True)
        if r.returncode:
            raise b.BusError(r.stderr.strip())
        self.kernel()

    def kernel(self):
        smt_off = (self.root / "smt/control").read_text().strip() == "off"
        online = [0]
        for n in range(1, 8):
            f = self.root / f"cpu{n}/online"
            if smt_off and n >= 4:
                f.write_text("0\n")
            if f.read_text().strip() == "1":
                online.append(n)
        (self.root / "online").write_text(",".join(map(str, online)) + "\n")


class FakeDeck(b.Bus):
    """Behaves like steamos-manager on a Steam Deck (values from steam-deck.toml)."""

    def __init__(self, broken=()):
        som = b.SOM_IF
        self.v = {
            (som + "TdpLimit1", "TdpLimit"): 15, (som + "TdpLimit1", "TdpLimitMin"): 3,
            (som + "TdpLimit1", "TdpLimitMax"): 15,
            (som + "GpuPerformanceLevel1", "AvailableGpuPerformanceLevels"):
                ["auto", "low", "high", "manual", "profile_peak"],
            (som + "GpuPerformanceLevel1", "GpuPerformanceLevel"): "auto",
            (som + "GpuPerformanceLevel1", "ManualGpuClock"): 1000,
            (som + "GpuPerformanceLevel1", "ManualGpuClockMin"): 200,
            (som + "GpuPerformanceLevel1", "ManualGpuClockMax"): 1600,
            (som + "CpuScaling1", "AvailableCpuScalingGovernors"): ["conservative", "ondemand", "userspace",
                                                                     "powersave", "performance", "schedutil"],
            (som + "CpuScaling1", "CpuScalingGovernor"): "schedutil",
            (som + "BatteryChargeLimit1", "MaxChargeLevel"): 100,
            (som + "BatteryChargeLimit1", "SuggestedMinimumLimit"): 10,
        }
        self.broken = set(broken)
        self.sets = []

    def get(self, target, iface, prop):
        if iface.split(".")[-1] in self.broken or (iface, prop) not in self.v:
            raise b.BusError(f"no {prop}")
        return self.v[(iface, prop)]

    def set(self, target, iface, prop, sig, value):
        if iface.split(".")[-1] in self.broken:
            raise b.BusError(f"cannot set {prop}")
        self.sets.append((prop, value))
        self.v[(iface, prop)] = value


_tmp = tempfile.TemporaryDirectory()
sysfs = FakeCpuSysfs(Path(_tmp.name) / "cpu")
cpu = b.Cpu(sysfs.root, sysfs.run)
deck = FakeDeck()
caps = b.read_caps(deck, cpu)
check(caps.supported and caps.tdp and caps.gpu and caps.cpu and caps.smt and caps.boost and caps.charge_limit,
      "Deck capabilities found")
check((caps.tdp_min, caps.tdp_max, caps.gpu_min, caps.gpu_max, caps.cores) == (3, 15, 200, 1600, 8),
      "limits come from the device (3-15 W, 200-1600 MHz, 8 threads)")

# Max performance
deck.sets.clear()
probs = b.apply(deck, caps, b.mode_profile("max", caps), "schedutil", cpu)
s = dict(deck.sets)
check(not probs, "max: no problems")
check(s["TdpLimit"] == 15 and s["GpuPerformanceLevel"] == "manual" and s["ManualGpuClock"] == 1600,
      "max: 15 W and GPU locked at 1600 MHz")
check(s["CpuScalingGovernor"] == "performance" and cpu.boost_on() and cpu.threads_online() == 8,
      "max: performance governor, boost on, all threads")
check(sysfs.calls == [], "nothing CPU-related is changed when it's already right")

# Back to Balanced restores the defaults
deck.sets.clear()
b.apply(deck, caps, b.mode_profile("balanced", caps), "schedutil", cpu)
s = dict(deck.sets)
check(s["TdpLimit"] == 15 and s["GpuPerformanceLevel"] == "auto" and "ManualGpuClock" not in s,
      "balanced: full power limit, GPU automatic")
check(s["CpuScalingGovernor"] == "schedutil" and cpu.boost_on() and cpu.smt_on(),
      "balanced: original governor, boost and SMT on")

# Battery saver
deck.sets.clear()
b.apply(deck, caps, b.mode_profile("battery", caps), "schedutil", cpu)
s = dict(deck.sets)
check(s["TdpLimit"] == b.BATTERY_TDP and not cpu.boost_on(), "battery: lower power limit, no boost")
check((sysfs.root / "cpufreq/boost").read_text().strip() == "0", "the helper wrote boost=0")

# Custom values are kept inside the device limits
deck.sets.clear()
sysfs.calls.clear()
b.apply(deck, caps, b.Profile(tdp=40, gpu_mhz=3000, smt=False, cores=8), "", cpu)
s = dict(deck.sets)
check(s["TdpLimit"] == 15 and s["ManualGpuClock"] == 1600, "custom: never above the device maximum")
check(not cpu.smt_on() and cpu.threads_online() == 4, "custom: SMT off halves the threads (8 -> 4)")
check(sysfs.calls[0] == ["smt", "off"], "SMT is changed before the thread count")
deck.sets.clear()
b.apply(deck, caps, b.Profile(tdp=1, gpu_mhz=50, cores=0), "", cpu)
s = dict(deck.sets)
check(s["TdpLimit"] == 3 and s["ManualGpuClock"] == 200 and cpu.threads_online() == 1,
      "custom: never below the device minimum (1 thread stays on)")
sysfs.calls.clear()
b.apply(deck, caps, b.Profile(smt=False), "", cpu)
sysfs.calls.clear()
b.apply(deck, caps, b.Profile(cores=6), "", cpu)
check(cpu.smt_on() and cpu.threads_online() == 6 and sysfs.calls[0] == ["smt", "on"],
      "SMT back on, then 6 threads (cpu0-5)")
check((sysfs.root / "online").read_text().strip() == "0,1,2,3,4,5", "threads 0-5 online, 6-7 off")

# Unknown governor is not sent
deck.sets.clear()
b.apply(deck, caps, b.Profile(governor="turbo"), "", cpu)
check("CpuScalingGovernor" not in dict(deck.sets), "an unavailable governor is skipped")

# Missing pieces: the rest still works, problems are reported
part = FakeDeck(broken={"GpuPerformanceLevel1"})
pcaps = b.read_caps(part, cpu)
check(pcaps.tdp and not pcaps.gpu and any("GPU clock" in e for e in pcaps.errors),
      "without GPU control: power limit still works, GPU reported missing")
part.broken.add("TdpLimit1")
check(any("Power limit" in p for p in b.apply(part, pcaps, b.Profile(), "", cpu)), "a failed setting is reported")
nosmt = FakeCpuSysfs(Path(_tmp.name) / "cpu2", smt=False)
ncaps = b.read_caps(FakeDeck(), b.Cpu(nosmt.root, nosmt.run))
check(ncaps.cpu and not ncaps.smt, "a CPU without SMT control: thread count only")
b.apply(FakeDeck(), ncaps, b.Profile(smt=False, cores=3), "", b.Cpu(nosmt.root, nosmt.run))
check(nosmt.calls == [["threads", "3"]], "SMT is not touched where it can't be changed")

# Charge limit
deck.sets.clear()
b.set_charge_limit(deck, caps, 80)
b.set_charge_limit(deck, caps, 2)
b.set_charge_limit(deck, caps, None)
check([v for p, v in deck.sets] == [80, 10, 100], "charge limit 80 %, at least the suggested minimum, off = 100 %")

# Live values
deck.v[(b.SOM_IF + "GpuPerformanceLevel1", "GpuPerformanceLevel")] = "manual"
live = b.read_live(deck, caps, cpu)
check(live.tdp == 15 and live.gpu_mhz == 200 and live.cores == 8 and live.smt and live.boost, "live values are read")

# Config round trip and per-app rules
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "performance.json"
    cfg = b.Config(mode="battery", custom=b.Profile(tdp=10, smt=False),
                   apps=[b.AppRule("RPCS3", "rpcs3", "custom", b.Profile(tdp=15, cores=6)),
                         b.AppRule("Some game", "Game.exe", "max")],
                   charge_limit=80, default_governor="schedutil")
    cfg.save(path)
    back = b.Config.load(path)
    check(back == cfg, "config saves and loads unchanged")
    path.write_text("{broken")
    check(b.Config.load(path) == b.Config(), "a damaged config falls back to defaults")
    path.write_text(json.dumps({"mode": "warp", "apps": [{"match": ""}, {"match": "x", "mode": "?"}]}))
    odd = b.Config.load(path)
    check(odd.mode == "balanced" and len(odd.apps) == 1 and odd.apps[0].mode == "max",
          "unknown modes and empty rules are ignored")

    p, mode, rule = b.wanted(back, caps, {"bash", "plasmashell"})
    check(mode == "battery" and rule is None, "no app running: the chosen mode")
    p, mode, rule = b.wanted(back, caps, {"rpcs3", "bash"})
    check(rule.name == "RPCS3" and p.cores == 6, "RPCS3 running: its own settings")
    p, mode, rule = b.wanted(back, caps, {"game"})
    check(rule.name == "Some game" and mode == "max", "a Windows game matches with or without .exe")

    # Process scan on a fake /proc
    proc = Path(tmp) / "proc"
    for pid, comm, argv in (("10", "rpcs3", b"/app/bin/rpcs3\0--no-gui\0"),
                            ("11", "wine64-preload", b"C:\\Games\\Big Game\\BigGame.exe\0"),
                            ("12", "bash", b"bash\0"), ("self", "x", b"x\0")):
        (proc / pid).mkdir(parents=True)
        (proc / pid / "comm").write_text(comm + "\n")
        (proc / pid / "cmdline").write_bytes(argv)
    names = b.process_names(proc, (proc / "10").stat().st_uid)
    check({"rpcs3", "biggame.exe", "biggame", "bash"} <= names, "running programs found, incl. Windows .exe names")

check(b.describe(b.mode_profile("max", caps), caps) == "15 W · GPU 1600 MHz · 8 CPU threads · performance",
      "summary text")

print("all passed" if not FAILED else f"{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
