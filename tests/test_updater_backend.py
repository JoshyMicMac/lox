"""Tests for the Lox Updater backend. Runs anywhere with Python 3.12+:

    python tests/test_updater_backend.py [--online]

--online also checks parsing of the real GE-Proton releases on GitHub.
"""

import hashlib
import io
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "system_files/usr/lib/lox/updater"))

TMP = Path(tempfile.mkdtemp(prefix="lox-updater-test-"))
os.environ["LOX_TEST_HOME"] = str(TMP / "home")
os.environ["LOX_TEST_SYSFS"] = str(TMP / "sys")

from lox_updater import backend as b  # noqa: E402

failures = 0


def check(cond, what):
    global failures
    print(("ok   " if cond else "FAIL ") + what)
    failures += 0 if cond else 1


def fake_proton(base: Path, name: str, size: int = 1000):
    d = base / name
    (d / "files").mkdir(parents=True)
    (d / "proton").write_text("#!/usr/bin/env python3\n")
    (d / "files" / "blob").write_bytes(b"x" * size)


# --- installed builds, newest/pinned/removable --------------------------------
for n in ("GE-Proton9-27", "GE-Proton10-3", "GE-Proton11-16-x86_64", "GE-Proton11-17-x86_64"):
    fake_proton(b.steam_compat(), n)
fake_proton(b.steam_compat(), "UMU-Proton-9.0-3")
fake_proton(b.steam_compat(), "MyCustomProton")
pre = b.prefixes_dir() / "someapp" / ".lox"
pre.mkdir(parents=True)
(pre / "app.conf").write_text('LOX_PROTON=GE-Proton10-3\n#LOX_PROTON=GE-Proton9-27\n')

builds = {x.name: x for x in b.installed_protons()}
check(list(builds)[0] == "GE-Proton11-17-x86_64", "natural sort puts GE-Proton11-17 first")
check(builds["GE-Proton11-17-x86_64"].newest_of_kind and not builds["GE-Proton11-16-x86_64"].newest_of_kind,
      "newest GE-Proton is marked newest")
check(builds["GE-Proton10-3"].pinned_by == ["someapp"], "per-app pin is detected")
check(builds["GE-Proton9-27"].pinned_by == [], "commented-out pin is ignored")
check(builds["UMU-Proton-9.0-3"].newest_of_kind, "UMU-Proton newest tracked separately")
old = sorted(x.name for x in b.removable_old_versions())
check(old == ["GE-Proton11-16-x86_64", "GE-Proton9-27"], f"cleanup candidates are only unused old GE builds: {old}")
try:
    b.remove_proton(builds["GE-Proton10-3"])
    check(False, "pinned build refused")
except RuntimeError:
    check(True, "pinned build refused")
b.remove_proton(builds["GE-Proton9-27"])
check(not (b.steam_compat() / "GE-Proton9-27").exists(), "unused old build removed")

# --- user settings -------------------------------------------------------------
b.set_user_setting("LOX_PROTON", "GE-Proton11-16-x86_64")
b.set_user_setting("LOX_RUNNER", "wine")
b.set_user_setting("LOX_PROTON", "GE-Proton11-17-x86_64")
txt = b.user_conf().read_text()
check(txt.count("LOX_PROTON=") == 1 and 'LOX_PROTON="GE-Proton11-17-x86_64"' in txt and 'LOX_RUNNER="wine"' in txt,
      "settings file updated in place")
check(b.installed_protons()[0].pinned_by == ["default"], "default pin protects the build")

# --- install: checksum verified, archive layout checked --------------------------
src = TMP / "release"
src.mkdir()
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tf:
    for name, data in (("GE-Proton99-1-x86_64/proton", b"#!/bin/sh\n"), ("GE-Proton99-1-x86_64/files/x", b"abc")):
        ti = tarfile.TarInfo(name)
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
(src / "GE-Proton99-1-x86_64.tar.gz").write_bytes(buf.getvalue())
good_sum = hashlib.sha512(buf.getvalue()).hexdigest() + "  GE-Proton99-1-x86_64.tar.gz\n"


def fake_download(url, dest, progress, label, size=0):
    if url == "sum":
        Path(dest).write_text(FAKE_SUM)
    else:
        shutil.copy(src / "GE-Proton99-1-x86_64.tar.gz", dest)
    progress(label, 1.0)


b._download = fake_download
rel = b.Release("GE-Proton99-1", "2099-01-01", "tar", "GE-Proton99-1-x86_64.tar.gz", 0, "sum")
FAKE_SUM = "0" * 128 + "  x\n"
try:
    b.install_release(rel, lambda m, f: None)
    check(False, "bad checksum rejected")
except RuntimeError as e:
    check("Checksum mismatch" in str(e) and not (b.steam_compat() / "GE-Proton99-1-x86_64").exists(),
          "bad checksum rejected, nothing installed")
FAKE_SUM = good_sum
dest = b.install_release(rel, lambda m, f: None)
check(dest.name == "GE-Proton99-1-x86_64" and (dest / "proton").exists(), "good release installed under its folder name")
check(b.is_installed(rel), "is_installed recognises it")
check(not any(p.name.startswith(".lox-unpack") for p in b.steam_compat().iterdir()), "no temp folders left behind")

# --- GPUs + driver advice ------------------------------------------------------------
def fake_gpu(addr, vendor, device, boot_vga="0", cls="0x030000"):
    if os.name == "nt":
        addr = addr.replace(":", "_")  # Windows can't have ':' in file names (test only)
    d = Path(os.environ["LOX_TEST_SYSFS"]) / "bus/pci/devices" / addr
    d.mkdir(parents=True)
    (d / "class").write_text(cls + "\n")
    (d / "vendor").write_text("0x" + vendor + "\n")
    (d / "device").write_text("0x" + device + "\n")
    (d / "boot_vga").write_text(boot_vga + "\n")


fake_gpu("0000:00:02.0", "8086", "a7a0", "1")
fake_gpu("0000:01:00.0", "10de", "2860")           # RTX 40 laptop GPU
fake_gpu("0000:00:1f.3", "8086", "51c8", cls="0x040300")  # audio, must be ignored
gpus = b.detect_gpus()
check(len(gpus) == 2 and gpus[1].is_nvidia and gpus[1].nvidia_open_supported, "GPUs found, RTX recognised")
adv = b.driver_advice(gpus, "lox", False)
check(adv.recommended_image == "lox-nvidia" and adv.hybrid, "hybrid RTX laptop -> lox-nvidia + hybrid hint")
check(b.driver_advice([b.Gpu("x", "10de", "1b80", "nouveau", True)], "lox", False).recommended_image == "lox",
      "GTX 1080 (Pascal) -> stay on lox (open driver can't run it)")
check(b.driver_advice([b.Gpu("x", "1002", "73bf", "amdgpu", True)], "lox-nvidia", False).recommended_image == "lox",
      "AMD on lox-nvidia -> recommend lox")
check(b.driver_advice([b.Gpu("x", "1002", "163f", "amdgpu", True)], "lox", True).recommended_image == "lox-deck",
      "Steam Deck: lox-deck")
with tempfile.TemporaryDirectory() as _d:
    _p = Path(_d)
    (_p / "sys_vendor").write_text("Valve\n")
    (_p / "board_name").write_text("Galileo\n")
    check(b.is_steam_deck(_p), "Steam Deck OLED is recognised")
    (_p / "board_name").write_text("Something\n")
    check(not b.is_steam_deck(_p), "other Valve hardware is not a Deck")
check("virtual machine" in " ".join(b.driver_advice([b.Gpu("x", "1414", "5353", "hyperv_drm", True)], "lox", False).details),
      "Hyper-V VM recognised")

# --- image status parsing ------------------------------------------------------------
st = b.parse_bootc_status({"status": {"booted": {"image": {"image": {"image": "ghcr.io/joshymicmac/lox:latest"},
                                                              "version": "latest.20261210"}},
                                      "rollback": {"image": {}}, "staged": None}})
st.base_image = "ghcr.io/ublue-os/bazzite:stable@sha256:abc"
check((st.image_name, st.registry_path, st.tag, st.rollback_available, st.frozen) ==
      ("lox", "ghcr.io/joshymicmac", "latest", True, True), "bootc status parsed")
check(b.switch_command(st, "lox-nvidia") == ["pkexec", "bootc", "switch", "ghcr.io/joshymicmac/lox-nvidia:latest"],
      "switch command targets the same registry and tag")
st2 = b.parse_rpm_ostree_status({"deployments": [
    {"booted": True, "container-image-reference": "ostree-image-signed:docker://ghcr.io/joshymicmac/lox-nvidia:latest",
     "version": "x"}, {"booted": False}]})
check(st2.image_name == "lox-nvidia" and st2.rollback_available, "rpm-ostree status parsed")

# --- Windows apps ("Apps & features") ------------------------------------------------
pfx = b.prefixes_dir() / "7zip"
(pfx / "drive_c/Program Files/7-Zip").mkdir(parents=True)
(pfx / "drive_c/Program Files/7-Zip/Uninstall.exe").write_bytes(b"MZ")
(pfx / "system.reg").write_text(r"""WINE REGISTRY Version 2
;; All keys relative to \\Machine

#arch=win64

[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\7-Zip] 1702000000
#time=1da2c3e4f5a6b7c
"DisplayIcon"="C:\\Program Files\\7-Zip\\7zFM.exe"
"DisplayName"="7-Zip 23.01 (x64)"
"DisplayVersion"="23.01"
"NoModify"=dword:00000001
"UninstallString"="\"C:\\Program Files\\7-Zip\\Uninstall.exe\" /S"

[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{0D3E}] 1702000000
"DisplayName"="Microsoft Visual C++ 2022 X64 Minimum Runtime"
"UninstallString"="MsiExec.exe /X{0D3E}"

[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{SYS}] 1702000000
"DisplayName"="Hidden System Thing"
"SystemComponent"=dword:00000001

[Software\\Wow6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{CAFE}] 1702000000
"DisplayName"="Caf\xe9 Tool"
"UninstallString"=str(2):"MsiExec.exe /I{CAFE}"

[Software\\Microsoft\\Windows\\CurrentVersion\\Run] 1702000000
"DisplayName"="not an uninstall key"
""", encoding="utf-8")
(b.apps_dir()).mkdir(parents=True, exist_ok=True)
icons = b.data_home() / "lox" / "icons"
icons.mkdir(parents=True, exist_ok=True)
(icons / "abc.png").write_bytes(b"png")
(b.apps_dir() / "lox-7zip-7-zip-file-manager.desktop").write_text(
    f"[Desktop Entry]\nName=7-Zip File Manager\nIcon={icons / 'abc.png'}\nExec=lox-run\n")
(b.apps_dir() / "lox-other-thing.desktop").write_text("[Desktop Entry]\nName=Other\n")

apps = {a.key: a for a in b.list_apps()}
a7 = apps["7zip"]
names = [p["DisplayName"] for p in a7.programs]
check(names == ["7-Zip 23.01 (x64)", "Microsoft Visual C++ 2022 X64 Minimum Runtime", "Caf\u00e9 Tool"],
      f"uninstall entries read, system components skipped, \\x escapes decoded: {names}")
check(a7.title == "7-Zip 23.01 (x64)", "app title comes from the registry, runtimes hidden")
check([p["DisplayName"] for p in a7.main_programs] == ["7-Zip 23.01 (x64)", "Caf\u00e9 Tool"],
      "uninstallable programs exclude VC++ runtimes")
check([m[0] for m in a7.menu] == ["7-Zip File Manager"], "only this prefix's menu entries are listed")
cmd = b.uninstall_command(a7, a7.programs[0])
check(cmd[:5] == ["lox-run", "--prefix", "7zip", "--cmd", "--"] and Path(cmd[5]).parts[-2:] == ("7-Zip", "Uninstall.exe")
      and cmd[6:] == ["/S"], f"uninstaller path mapped into the prefix: {cmd}")
check(b.uninstall_command(a7, a7.programs[2])[5:] == ["msiexec", "/x{CAFE}", "/qb"], "MSI packages are found and uninstalled with msiexec /x")
b.remove_app(a7)
check(not pfx.exists() and not (icons / "abc.png").exists()
      and not (b.apps_dir() / "lox-7zip-7-zip-file-manager.desktop").exists()
      and (b.apps_dir() / "lox-other-thing.desktop").exists(),
      "remove_app deletes prefix, its menu entries and icons, nothing else")

# --- /home is a link to /var/home on installed systems -------------------------------
if os.name != "nt":
    (TMP / "link").symlink_to(TMP / "home")
    real = str((b.steam_compat() / "GE-Proton11-16-x86_64").resolve())
    os.environ["LOX_TEST_HOME"] = str(TMP / "link")
    orig_running, b._running_paths = b._running_paths, lambda: [real + "/files/bin/wineserver"]
    check({x.name: x for x in b.installed_protons()}["GE-Proton11-16-x86_64"].running,
          "a running Proton is recognised through the /home link")
    b._running_paths = orig_running
    os.environ["LOX_TEST_HOME"] = str(TMP / "home")

# --- portable apps, release file names, version text ---------------------------------
port = b.prefixes_dir() / "dolphin-05980c38" / ".lox"
port.mkdir(parents=True)
(port / "program").write_text("/home/x/Downloads/Dolphin-x64/Dolphin.exe\n")
check({a.key: a for a in b.list_apps()}["dolphin-05980c38"].title == "Dolphin", "portable app is named after its .exe")


def fake_rel(tag, *stems):
    return {"tag_name": tag, "assets": [{"name": s + e, "size": 1, "browser_download_url": s + e}
                                        for s in stems for e in (".sha512sum", ".tar.gz")]}


r = b._release_from_json(fake_rel("GE-Proton11-17", "GE-Proton11-17-aarch64", "GE-Proton11-17-x86_64", "GE-Proton11-17"))
check(r and r.tarball_name == "GE-Proton11-17-x86_64.tar.gz" and r.checksum_url == "GE-Proton11-17-x86_64.sha512sum",
      "x86_64 build and its own checksum are picked")
check(r and b.is_installed(r), "a release umu installed counts as installed")
r = b._release_from_json(fake_rel("GE-Proton10-3", "GE-Proton10-3"))
check(r and r.tarball_name == "GE-Proton10-3.tar.gz", "older releases without -x86_64 still work")
check(b.parse_rpm_ostree_status({"deployments": [{"booted": True, "version": None, "timestamp": 1797045492}]})
      .booted_version.startswith("built 2026-12-"), "build date shown when the image has no version")

# --- live GitHub ------------------------------------------------------------------------
if "--online" in sys.argv:
    latest = b.latest_ge()
    check(latest is not None and latest.tarball_name.endswith("x86_64.tar.gz") and latest.checksum_url.endswith("sha512sum"),
          f"latest GE-Proton parsed: {latest and latest.tag}")
    rels = b.ge_releases(5)
    check(len(rels) >= 3 and all(r.tarball_url for r in rels), f"release list parsed: {[r.tag for r in rels]}")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'all passed' if not failures else f'{failures} FAILED'}")
sys.exit(1 if failures else 0)
