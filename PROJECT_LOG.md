# Lox: project log

Newest entries first. Each session: what changed, what was decided, and what is still open.

---

## 2026-12-20: Steam Deck edition and Lox Performance

### Done
- Git history squashed into one commit and force-pushed (owner's request), so no commit mentions Claude. Old history
  kept locally as `backup/history-before-squash`. GitHub's contributor sidebar still showed @claude right after, from
  its cache; the closed Dependabot PR #1 still points at an old commit.
- New edition `lox-deck`, based on `bazzite-deck:stable` pinned to the same 2026-12-07 build as the other bases.
  `build_files/deck.sh`: logs in to Plasma (Bazzite's `/etc/bazzite/desktop_autologin`), removes the Game Mode
  sessions and the "Return to Gaming Mode" icon, turns lox-mouse off. Steam keeps starting quietly at login on the
  Deck, because its desktop configuration is what drives the trackpads and buttons.
- Lox Performance (`lox-performance`): modes Battery saver / Balanced / Max performance / Custom, per-program
  settings that switch automatically, battery charge limit, tray icon. Power, GPU, governor and charge limit go
  through steamos-manager (Deck limits 3-15 W, GPU 200-1600 MHz from Valve's device file). CPU threads, SMT and boost
  go through Lox's helper `lox-cpu-control` (pkexec, no password for the active user). Bazzite masks PowerStation on
  Valve hardware, so it isn't used.
- Lox Updater recognises a Steam Deck (DMI Valve Jupiter/Galileo) and recommends lox-deck; the ISO workflow can build
  a lox-deck installer.

### Tested (VM, with a stand-in for steamos-manager that has the Deck's limits)
- PASS: window and tray start, read the limits, apply Balanced at login; a program rule (Max performance while
  "rpcs3" runs) switched within 3 s and back when it closed; Custom 10 W / 900 MHz / 3 threads and an 80 % charge
  limit were applied; the thread change really took CPUs offline (VM 0-5 -> 0-2 -> 0-5) without a password when
  started from the desktop; failures show a notification. 31 backend checks, including the real helper script.
- Not possible in a VM: the real steamos-manager, SMT and boost (the VM has neither), the Deck build itself
  (needs the image build), Game Mode really staying away, controls without Steam. Needs testing on a real Deck.
- Known: the mode buttons can't be reached with Tab.
- Image builds broke (all editions): Fedora's repos moved on while the base is frozen, so the taskbar plugin's
  -devel packages came in newer than the image's KDE (KF6Package 6.33 vs 6.32, KF6Bookmarks missing). The plugin
  build now pins every kf6-*/qt6-* -devel package to the image's exact version, and if CMake still fails it skips
  the plugin with a warning instead of failing the whole image.

## 2026-12-12: Second VM test (double-click, VC++, Lox Updater, lock screen)

### PASS
- Double-clicking the official Windows build of the Dolphin emulator (2609b, portable) opens it, **sandboxed** (default).
  Dolphin (file manager) shows the .exe's own icon. Start-up is about 5 s once prepared; the 84 s seen on
  2026-12-11 was a one-off.
- VC++ detected through the Qt DLLs; `vcrun2022` installs Microsoft's real DLLs (vcruntime140.dll 14.44).
- Lox Updater, run off-screen as the real user: all four tabs load; installed GE-Proton11-15, cleanup removed
  11-15 + 11-17 and kept 11-18; uninstalling 7-Zip (its uninstaller with /S) removed prefix and menu entry.
- Lock screen shows the Lox wallpaper. `bootc upgrade` fetched 456 MB and applied (with the /boot workaround).

### Fixed
- A damaged VC++ download made every launch retry the install and show "first launch only". lox-run now retries once
  in the same launch, gives up after 3 failed launches (`.lox/deps.failed`) and says so. **Don't use winetricks
  --force**: the pinned checksum matches Microsoft's current signed file; the VM's copy was the bad one.
- Double-clicking again while an app is being prepared queued extra copies: now ignored with a notification.
  The prefix lock is no longer inherited by Wine's background processes.
- Lox Updater: GE releases now ship `-x86_64` and plain archives; it picked the plain one and offered an installed
  version as new. Portable apps show the .exe's name and icon. The System tab shows the build date.

### Installer ISO
- `installer/` + `.github/workflows/build-iso.yml`: live Lox desktop + Anaconda web UI, made with titanoboa like
  Bazzite's ISO. Editions lox / lox-nvidia. First build worked (31 min, 7.6 GB). Installed from it in a new VM
  ("Lox ISO Test"): live desktop, welcome dialog, all installer pages, separate /boot, flatpak apps, first login OK.
- Found by that install, fixed:
  - $HOME is /home/NAME there, a link to /var/home/NAME: an .exe started from inside its own prefix got a new
    prefix, and Lox Updater would not see a running Proton. Both now compare real paths.
  - Images had no version label (lost in `ostree-rechunk`), so bootupd's `bootloader-update.service` failed on every
    install (`.bootc-aleph.json` version null). The Justfile now passes the labels on. Systems installed before
    this keep the failed unit.
  - Bazzite logo on the loading screen between login and desktop, and in the fedora-logo/bazzite-logo image files.
  - `__pycache__` was committed and shipped in the image.
- Logo is now just the L (owner's choice). Privacy: rpm-ostree-countme masked, Homebrew analytics off. Lox's own code
  contacts only GitHub (GE-Proton releases) and ghcr.io.

### Bazzite apps removed
- `build_files/remove-apps.sh`: Bazzite Portal (+ its search plugin, which offered to switch to Bazzite's
  testing track), Bazzite Updater, the Documentation and Discourse menu entries, the Portal's taskbar pin, and
  Bazzite's terminal tips (now `/usr/share/lox/tips.md`). `updates/lox-unpin-removed.js` unpins it for existing users.
  Tested in the VM. What the Portal installed is still there as `ujust` commands.
- Lutris removed too (owner's choice, Steam stays): .exe files don't need it. Bazzite's Bazaar blocklist hid Lutris in
  the app store; that entry is removed so it can still be installed.
- Lox Updater: uninstalls MSI packages (REG_EXPAND_SZ command, `/x` instead of `/I`) and says whether an update was
  found. System update through the GUI password prompt tested in the VM.
- The "Lox ISO Test" VM froze once: VirtualBoxVM.exe itself crashed on the host (access violation in
  VCRUNTIME140.dll). Not a Lox problem; both VMs now use the host I/O cache.

### Final check of the ISO (image `5548ec9`, AMD/Intel edition, blank disk in "Lox ISO Test")
- PASS: live desktop, Lox logo and colours in the installer, install, boot without the ISO, login, new logo on the boot
  splash and login screen, no Bazzite apps or Lutris, 6 flatpak apps, no failed services. `bootloader-update.service` now
  works (the version label fix). 7-Zip installed from its .exe and opened; an .exe inside a prefix reuses that prefix.
- The first install attempt failed: "Blob digest mismatch" while unpacking. Not the ISO: its checksum matched 4 times,
  the failing blob and all 129 others verified twice inside the same VM, and the second attempt with the same ISO
  worked. Points to the test PC (or VirtualBox) corrupting data now and then. Same pattern earlier: corrupt winetricks
  download, bootc segfault, VirtualBox crash, Firefox segfault in the live system, unexplained Windows shutdowns.
- NVIDIA ISO (same commit) built, not tested.

### Open
- KDE asks "Would you like to launch this file?" on every .exe double-click (KIO OpenUrlJob treats it as a binary).
  Setting: kiorc `[Executable scripts] behaviourOnLaunch`. It also covers scripts and Linux programs: owner's decision.
- Unexplained corruption in this VM: 4 overwritten bytes in a 25 MB download (twice, different hashes), and two bootc
  processes crashing at the same instruction, which made uupd report "System Update failed" once. Reruns were fine, and
  12 downloads + a 3 GB write/read were clean. Suspects: VirtualBox on top of the Windows hypervisor, or the host.
- `ublue-os-media-automount` failed only in the shortcut VM (no fstab); fine on a normal install.
- Not tested: password prompts for system update/rollback/edition switch, uninstallers with a window, MSI uninstall.

---

## 2026-12-11: First real-system test (VM), fixes, branding finished

### VM test results (Lox `4acde48` image, installed with `bootc install to-disk`, VirtualBox on the owner's PC)
All PASS unless noted:
- binfmt `lox-exe` enabled (magic 4d5a → /usr/bin/lox-run); Fedora's wine binfmt masked.
- `xdg-mime` default for `.exe` and `.msi` = `lox-run.desktop`; Dolphin service menu installed.
- Steam / Bazzite Portal autostart gone: logging in shows a clean desktop.
- wine, umu-run, winetricks, bwrap present; Lox Updater backend imports; `list_apps()` shows
  "7-Zip 23.01 (x64)" with its uninstaller.
- lox-mouse active, created "Lox Windows Pointer", grabbed the VM's PS/2 mouse; KWin flat profile for it set.
- KDE defaults in the user session: NumLock on, XwaylandClientsScale, RGB subpixel, Ctrl+Shift+Esc → System Monitor.
- **Taskbar right-click shows "Task Manager  Ctrl+Shift+Esc"** (screenshot) and opens System Monitor; the panel
  uses `org.kde.lox.taskbarmenu` (`[ActionPlugins][1]`), the desktop keeps the standard menu.
- **7-Zip installer via `lox-run 7z2301-x64.exe /S`**: umu downloaded GE-Proton11-17 + steamrt4, installed in 20 s,
  exit 0; **menu entry "7-Zip File Manager" auto-created with extracted 48x48 icon**; KRunner finds it; launching
  it opens 7-Zip with its own taskbar icon (StartupWMClass works).
- `./7z.exe` via binfmt runs inside its prefix (84 s in this VM: nested virtualization on Hyper-V-backed WHP,
  83 s of it kernel time. Re-check the start-up time on real hardware).
- **Sandbox verified**: a Windows `cmd` run sandboxed could NOT read `~/secret.txt` or `~/.ssh/*` ("File not found"),
  could read `~/Documents`; Proton/pressure-vessel works nested in bwrap (exit 0, 26 s vs 21 s without).
  → **LOX_SANDBOX=1 is now the default**, as originally requested.

### Bugs found by the test, fixed
- Sandbox + Proton: `bwrap: Can't find source path /run/user/1000/bus`. The hidden D-Bus socket was still named in
  DBUS_SESSION_BUS_ADDRESS, so pressure-vessel tried to mount it. Fix: `--unsetenv DBUS_SESSION_BUS_ADDRESS`.
- `--cmd` with Windows built-ins (`cmd`, `msiexec`) under umu: `PermissionError: '<cwd>/cmd'` when the current
  folder isn't readable. Fix: lox-run now starts programs in their own folder (as Windows does) and built-ins in
  the prefix. This also matters for the Apps tab's MSI uninstall.
- Both were verified in the VM with the patched script (`bootc usr-overlay`).

### Branding, part 2
- Remaining Bazzite bits seen in the VM: Start button logo and wallpaper (desktop, lock and login screens).
  New: Lox wallpaper package (`/usr/share/wallpapers/Lox`, 4K JPEG), `lox-branding.js` Plasma update script (also
  appended to the default layout for new users) that swaps Bazzite's default wallpaper and Start icon (user choices
  are kept), Bazzite logo icon names overwritten with the Lox logo, lock screen (kscreenlockerrc) and login screen
  (plasmalogin defaults.conf). The update script was run live in the VM: Lox wallpaper and Start icon confirmed.

### Branding verified in the VM (after `bootc upgrade` to e77445f + reboot)
Boot splash shows the Lox logo (above it is the firmware/BGRT logo, the motherboard logo on real PCs), boot menu
entry "Lox (ostree:0)", `hostnamectl` → Operating System: Lox, hostname `lox`, login + lock screen + desktop
wallpaper = Lox, Start button = Lox logo, System Settings → About = "Lox 45, Desktop Edition" with logo and link,
terminal banner "Welcome to Lox". The update itself downloaded only 1.2 GB (13 of 128 layers).
Fixed after this check: image-info.json still had `image-tag: stable` (Lox publishes `:latest`; the banner and
Bazzite's ujust rebase helpers read it) → now `latest`; Nerd Font link icons in the banner showed as `****` → removed.

### Test-VM notes (for next time)
- The first `bootc upgrade` was lost at reboot: `ostree-finalize-staged: Remounting /boot read-write: Invalid argument`.
  Cause: `bootc install to-disk --filesystem btrfs` puts /boot inside the root fs, so systemd's GPT auto-generator
  mounts the ESP automount over /boot. Real installs (Bazzite installer, separate /boot) don't have this layout.
  Workaround in the VM: `systemctl stop boot.automount boot.mount; mount --bind -o ro /sysroot/boot /boot`, then stage
  again. For future test installs, give `bootc install to-disk` a separate /boot (`--block-setup` / partitioning) or
  add `systemd.gpt_auto=0`.
- Fresh bootc installs keep re-applying presets (`disable sshd.service`), so enabling sshd from outside doesn't stick.
  Use the kernel arg `systemd.wants=` on the BLS entry, plus a oneshot unit to create the test user.
- The EFI boot order prefers the installed disk; to boot the live ISO again, detach the disk and hot-plug it after boot.
- Background programs started over SSH need the session env from plasmashell (`WAYLAND_DISPLAY=wayland-1`,
  `XAUTHORITY=/run/user/1000/xauth_*`), or X11 apps hang on "Authorization required".

---

## 2026-12-10 (late): Lox branding, VM install

### Done
- **Branding: the system says Lox, not Bazzite** (owner request). `build_files/branding.sh` + assets in `system_files/`:
  os-release NAME/PRETTY_NAME/LOGO/links/BOOTLOADER_NAME/VARIANT_ID/IMAGE_ID/DEFAULT_HOSTNAME, `/etc/system-release`
  (GRUB), `image-info.json` (image-name/vendor/ref → ghcr.io/joshymicmac/lox[-nvidia], so Bazzite's ujust helpers
  don't point back at Bazzite), System Settings → About (`kcm-about-distrorc`, new logo
  `/usr/share/pixmaps/lox-logo.svg`, also the `lox-logo` icon), terminal welcome banner (`motd/template.md`), the fastfetch
  ASCII logo, and the Plymouth boot-splash watermark (149x43 PNG) with an initramfs rebuild (Bazzite's dracut call).
  `ID=bazzite` is kept on purpose (Bazzite's scripts check it). The rewrite was tested on Bazzite's real os-release.
  Not rebranded: the Bazzite Portal and Bazaar apps (they're apps), and the default wallpaper.
- **VM test running on the owner's PC** (Windows 11 Home → no Hyper-V; VirtualBox 7.2.6 was already installed): VM "Lox Test"
  in `D:\lox-vm`, booted the official Bazzite live ISO (checksum verified), and installed Lox **directly** with
  `bootc install to-disk` from `ghcr.io/joshymicmac/lox:latest` (a scratch disk holds the container storage; the live
  root is only 1.6 GB of RAM). Computer use couldn't attach to the VirtualBox window (no Start-menu entry), so
  the VM is driven with `VBoxManage controlvm … keyboardputstring/screenshotpng` + SSH (host port 2222, test key `~/.ssh/lox_vm`).

---

## 2026-12-10 (night): Taskbar menu built, Apps page, sandbox

### Done
- **Correction:** the pinned Bazzite `stable` is **Fedora 45** (CI installs `*.fc45` packages), not 44 as I assumed
  from the dated `stable-44.*` tags. lox-mouse is now compiled in a copy of the base image (was `fedora:44`),
  like the Plasma plugin, so both always match the image.
- **Taskbar right-click "Task Manager" plugin compiled in CI** against the base image's Plasma 6.8.4, and the
  shell defaults now point panels at `org.kde.lox.taskbarmenu` (build `ce1535e`, both images green).
- **Apps page** in Lox Updater (see the Lox Updater entry), plus `lox-run --prefix KEY --cmd -- PROGRAM`.
- **Sandbox (stretch goal)**: `LOX_SANDBOX=1` / `--sandbox` / Dolphin "Run in sandbox". bubblewrap with
  `--dev-bind / /`, then the home folder and `$XDG_RUNTIME_DIR` are replaced by tmpfs and only these are bound back:
  - rw: the prefix, the program's folder (never the home folder itself or anything above it; in that case only
    the .exe, read-only), XDG user dirs (not when they resolve to $HOME), umu runtime and cache, `LOX_SANDBOX_ALLOW`
  - ro: Proton builds, fonts, fontconfig, .Xauthority
  - runtime: `wayland-*` (not .lock), `pipewire-0`, `pulse/`, `xauth_*`. **No `bus`, no `systemd/`**: session
    D-Bus would let a program run commands outside via systemd/portals.
  - Stub-tested: the exact bwrap command line for an app in ~/Downloads/x/ and for an .exe in ~ itself,
    sandbox off, and the `--sandbox` override.
  - **Default OFF (my call):** umu/pressure-vessel nested inside bwrap has never run on real Linux. If it's
    broken, every app would fail on the first VM test. Turn it on by default (`/usr/share/lox/lox.conf`) once
    the checks below pass.

- **Installer ISO: not possible with bootc-image-builder.** The *Build disk images* run failed: anaconda-iso
  stops with `requested repository not found: for distribution "bazzite-45"` (BIB only builds installers for
  distros it has repo definitions for). qcow2 failed on `customizations.filesystem: not supported` and an
  osbuild `mount … permission denied` (Ubuntu's AppArmor user-namespace restriction). Changes: the ISO leg is out of the
  matrix, disk.toml is now empty, and the workflow relaxes the AppArmor sysctls. Retry (run 48662728102): the
  `customizations.filesystem` error is gone, but osbuild still fails with `mount: /run/osbuild/containers/storage:
  permission denied`, so the AppArmor userns sysctls were not the cause. Next ideas: run BIB directly with
  `--security-opt apparmor=unconfined` instead of the action, try the `ubuntu-24.04` runner, or check the
  bootc-image-builder-action issues for ubuntu-26.04. The VM route doesn't need it.
  **VM testing route now: official Bazzite ISO → `bootc switch ghcr.io/joshymicmac/lox:latest`** (README),
  before the first desktop login so Lox's per-user defaults apply.
- **Open problem: a real Lox installer ISO.** Universal Blue's own answer is
  [titanoboa](https://github.com/ublue-os/titanoboa) (live ISO + installer). It needs the image to ship
  `/usr/lib/bootc-image-builder/iso.yaml`, a live-capable initramfs and an installer, the way Bazzite's
  `installer/` flavour does. That's a separate piece of work: a "lox-installer" image variant + titanoboa action.

### NOT verified yet
- [ ] Sandbox on Linux: pressure-vessel (bwrap inside bwrap, user namespaces) starts, Wayland/XWayland and
      sound work, and `cat ~/.ssh/*` from a Wine cmd.exe inside fails while ~/Documents works.
- [ ] Sandbox + system Wine runner: `wineserver --wait` outside still sees the sandboxed wineserver (shared /tmp).

---

## 2026-12-10 (evening): Exact Windows mouse curve, base image frozen

### Decisions (owner)
- **Base image frozen**: kernel and "stuff like that" off until the owner says to turn them back on.
  Implemented as a digest pin of both bases in `build.yml` (+ `image-template.env`, Renovate disabled for them):
  - bazzite `stable@sha256:c26449834016a830bd5531fdb96b100d709752b180012d941569bf778593a27f`
  - bazzite-nvidia-open `stable@sha256:42a5f8ab10f43f40998ee7ebaca9dc445e347a59439ec11b5f475bf1eb6e8d07`
  - **This also freezes security updates** for the kernel, Mesa and KDE. To unfreeze, delete the `@sha256:…` parts.
    (lox-mouse doesn't need the freeze: it's userspace, with no kernel module.)
- Mouse must be the **exact** Windows curve now, not after Plasma 6.9 ships its curve editor.

### Done
- **Measured Windows 11 on the owner's PC** (`tools/winmouse/measure*.py`; raw data in `tools/winmouse/data/`):
  synthetic `SendInput` reports, which go through Windows' acceleration, with default settings
  (EPP on, slider 10, stock curves, 2560x1440 at 100%).
- **Reverse-engineered model** (`tools/winmouse/model.py`), which matches **122/122** recorded runs report for report:
  speed = max+min/2, curve x = speed/3.5, linear segments of SmoothMouseY over X, output x0.8,
  remainder carried and truncated toward zero, no time dependence. Speeding up into a higher segment
  averages the previous and current segment lines: the documented "out of sync" quirk, now pinned down exactly.
- **`lox-mouse`** (C, `src/lox-mouse/`): evdev grab → model → uinput "Lox Windows Pointer" (1209:0001).
  The image build compiles it in a Fedora 44 stage and runs `test_ballistics` against 26,400 golden reports from
  the Python model (0 mismatches locally). KWin gets a flat 1:1 profile for the virtual device via `/etc/xdg/kcminputrc`.
  Fullscreen windows switch to raw 1:1 (KWin script → systemd user unit → control socket).

- **Taskbar right-click → "Task Manager"** (owner wants the Windows right-click entry, not a pinned icon).
  Plasma has no setting for custom panel-menu entries, so `src/lox-taskbarmenu/` is a small C++ containment-action
  plugin: Plasma's standard panel menu (Add Widgets / applet entries / panel settings / Remove while editing) with
  "Task Manager" (Plasma System Monitor, shows Ctrl+Shift+Esc) on top. It's built in a copy of the base image
  against its exact Plasma/KF6/Qt (`build-in-image.sh`). If matching `-devel` packages are gone (frozen base +
  moving repos), the plugin is skipped with a warning and the standard menu stays. `build.sh` switches
  `[Panel][ContainmentActions]` in the desktop shell's `defaults` to `org.kde.lox.taskbarmenu`.

- **Run on dedicated GPU** (hybrid laptops): `lox-run --dgpu`, `LOX_DGPU=1` per app or globally, and a Dolphin
  action. Sets `DRI_PRIME=1`, plus the NVIDIA PRIME offload variables when the NVIDIA driver is loaded.
- **Lox Updater** (`lox-updater`, PyQt6, menu entry "Lox Updater"):
  - *Proton & Wine*: default runner + Proton version (newest GE / newest UMU / stay on a version), installed
    builds with size and status, check/install the newest GE-Proton or an older one (SHA-512 verified, unpacked into
    `~/.local/share/Steam/compatibilitytools.d/<archive folder>`, which is exactly where umu looks), remove, and
    clean up. Cleanup never removes the newest build per kind, builds pinned in lox.conf/app.conf, or running ones.
    Why: with `LOX_PROTON=GE-Proton`, umu adds a ~1 GB folder per GE release and never deletes old ones
    (checked in umu's `umu_proton.py`). `GE-Latest` updates in place but deletes the folder first, which could
    break a running game.
  - *Graphics drivers*: GPUs from sysfs (+ lspci names). Recommends `lox` vs `lox-nvidia`. NVIDIA older than
    Turing (device id < 0x1E00, heuristic) stays on `lox`, because the open driver doesn't support it. Hybrid and VM
    hints, plus a one-click `pkexec bootc switch` to the other edition (same registry/tag).
  - *System*: edition/version, update (`pkexec bootc upgrade`), rollback, restart. Shows a notice when the base is
    frozen (reads `/usr/share/lox/image-info`, written at build time).
  - *Apps* (first tab, like Windows' "Apps & features"): one row per prefix, named from the prefix's Windows
    registry (`…\CurrentVersion\Uninstall` in system.reg/user.reg, incl. Wow6432Node; system components and
    VC++/.NET/DirectX runtimes hidden) or its menu entry. Size, last used, runner. *Uninstall* runs the app's own
    UninstallString inside its prefix via the new `lox-run --prefix KEY --cmd -- PROGRAM`, then offers to delete
    the leftovers. *Remove completely* deletes the prefix, its menu entries, icons and log.
  - Backend tests: `tests/test_updater_backend.py` (31 checks; CI runs it before every build; `--online` also
    checks the real GitHub releases). The window was smoke-tested off-screen on Windows with screenshots.

### NOT verified yet (needs real hardware; Hyper-V's mouse is an absolute tablet, so lox-mouse ignores it in a VM)
- [ ] KWin applies the per-device `[Libinput][4617][1][Lox Windows Pointer]` flat profile from `/etc/xdg`.
- [ ] libinput flat + speed 0 is exactly 1:1 for a uinput device with no MOUSE_DPI (expected: normalized at 1000 dpi = x1).
- [ ] Display scale: KWin moves in logical px, which should match Windows' DPI behaviour at 125%/150%. This was measured only at 100%.
- [ ] KWin script API (`workspace.windowActivated`, `fullScreenChanged`, `callDBus` to systemd) and the user unit start/stop.
- [ ] Mice whose motion node also reports keyboard keys are skipped on purpose (gaming mice with macro keys
      usually use a separate node). Touchpads aren't touched.
- [ ] Only the default pointer speed (10/20) is modelled; other slider values have their own multipliers (not measured).
- [ ] Lox Updater on Linux: Apps tab uninstall with a real installer (7-Zip, Notepad++), `bootc status --json` without root (falls back to `rpm-ostree status --json`),
      pkexec prompts for bootc, the GE-Proton install end to end (~600 MB), and the Breeze look of the window.
- [ ] Taskbar menu (VM-testable): "Task Manager" appears when right-clicking empty taskbar space and the
      task manager widget's empty area; the standard entries are still there. New users only: users whose
      `plasma-org.kde.plasma.desktop-appletsrc` already saved `[ActionPlugins]` keep the old menu.

---

## 2026-12-10 (later): Repo published, first CI build, app-menu entries

### Done
- Repo is public at https://github.com/JoshyMicMac/lox.
- **First CI build:** for both `lox` and `lox-nvidia`, the steps through *Build Image* passed. That means `dnf5 install wine` on top of
  Bazzite, `build.sh`, and `bootc container lint` all succeeded. (Rechunk/push were still running when this was written.)
- Disk-image workflow now logs root podman into GHCR, so it works while the package is still private.
  The first PR-triggered disk build failed with `403 Forbidden` because no image had been pushed yet. That was expected.
- **Kickoff/KRunner entries (requirement 5):** new `/usr/libexec/lox/lox-menu-sync` (Python, stdlib only):
  - parses `.lnk` files in the prefix's Start Menu + Desktop folders (LinkInfo path, environment-variable
    block, relative-path fallback). Tested against the 185 real shortcuts on a Windows 11 PC: 153 resolve, and
    the other 32 are Windows' own ID-list-only system shortcuts, which installers don't make.
  - writes `~/.local/share/applications/lox-<prefix>-<name>.desktop` → `lox-run --prefix <key> -- <exe>`,
    with the icon extracted by `wrestool`/`icotool`. It skips uninstallers, help files and `C:\windows`
    programs, and removes entries whose shortcut has disappeared (uninstalled apps).
  - `lox-run` no longer `exec`s the runner. It waits for it, runs the sync, then exits with the program's exit code.
    Sends a desktop notification "Added to the app menu: <name>".
  - Wine's `winemenubuilder` is disabled for both runners (`WINEDLLOVERRIDES`) to avoid duplicate entries
    and Windows apps taking over Linux file associations.
  - New: `lox-run --sync-menu FILE`, Dolphin action "Add installed shortcuts to app menu", `LOX_MENU_SYNC=0` to turn it off.

- **Desktop only (user decision):** Lox uses Bazzite's *desktop* images, which have no Game Mode
  (that's only in `bazzite-deck`). `build.sh` also removes the Steam autostart, the Bazzite Portal
  welcome app and the Bazzite announcement popup. Steam stays installed.

- **Windows-like defaults + 1440p text** (`build_files/kde-defaults.sh`, merged into `/etc/xdg` with `kwriteconfig6`):
  - Ctrl+Shift+Esc → Plasma System Monitor ("Task Manager"); Num Lock on at login.
  - Already Windows-like in Plasma 6, so left alone: Meta+E, Meta+D, Meta+L, Alt+Tab, double-click, bottom taskbar.
  - Startup apps: System Settings → Autostart already covers this. Nothing to add for now.
  - Text: `XwaylandClientsScale=true` (X11/Wine/Electron apps aren't upscaled → no blur), RGB subpixel AA +
    slight hinting in `kdeglobals` and fontconfig (ClearType-like; OLED users may prefer "None").
  - Wine side: `lox-run` sets each prefix's `LogPixels` from the desktop's `Xft.dpi` (125% → 120 DPI),
    once per scale change. `LOX_DPI=auto|off|<dpi>`.

### NOT verified yet
- [ ] `/etc/xdg/kglobalshortcutsrc` `[services][org.kde.plasma-systemmonitor.desktop]` is honoured by kglobalaccel for new users.
- [ ] KWin publishes `Xft.dpi` via xrdb under Wayland with `XwaylandClientsScale=true` (the auto-DPI depends on it), and `xrdb` is installed.
- [ ] `umu-run reg add …` works (same open question as `msiexec`/`winecfg`).
- [ ] Text actually looks sharp at 1440p/125% on real hardware (a VM can't judge this well).
- [ ] Icon extraction (`wrestool -x -t 14` + `icotool`) on a real Linux system; only the fallback icon was exercised on Windows.
- [ ] KDE picks up new `.desktop` files without logging out (should: kbuildsycoca watches the folder).
- [ ] umu-created prefixes keep `drive_c` directly in `$PREFIX` (umu adds a `pfx -> .` link), as the sync assumes.
- [ ] Shortcut user folder: Proton prefixes use `steamuser`, system Wine uses `$USER`. Both folders are scanned.

---

## 2026-12-10: Scaffold + minimal image

### Done
- Scaffolded from `ublue-os/image-template` at commit `d0875c3` (2026-11-29). Kept its Justfile,
  workflows, Renovate and disk configs. Removed `artifacthub-repo.yml`, renamed `iso-kde.toml` to `iso.toml`
  (the template's Justfile and workflow already referred to `iso.toml`).
- **Base: Bazzite `:stable`** (Fedora 44 Kinoite at time of writing) instead of bare `kinoite-main`.
  Bazzite already ships the gaming kernel, NVIDIA/hybrid-GPU support, Steam, gamescope, MangoHud,
  `umu-launcher` and `winetricks`, so those don't have to be maintained here.
- Two image variants in the CI matrix: `lox` (bazzite) and `lox-nvidia` (bazzite-nvidia-open).
- `build.sh`: installs Fedora `wine` + `icoutils`, masks Fedora's `/usr/lib/binfmt.d/wine.conf`,
  merges MIME defaults into Bazzite's `/etc/xdg/mimeapps.list`.
- `lox-run` wrapper v0.1.0: per-app prefixes, GE-Proton via umu (default) or system Wine,
  `.exe/.msi/.bat/.cmd/.lnk`, import scanning for VC++/d3dx9/PhysX/.NET, per-app `app.conf`,
  per-app logs, locking around prefix setup.
- binfmt rule `lox-exe` (MZ → `/usr/bin/lox-run`).
- Dolphin service menu: run with GE-Proton / UMU-Proton / system Wine, open prefix, app
  settings, winecfg, install VC++ runtime, winetricks GUI.
- Image signing is optional: it is skipped until a `SIGNING_SECRET` repo secret exists, so the first builds don't fail.
- ISO workflow rewrites `iso.toml` to point `bootc switch` at this repo's image.
- **VC++ runtime (user request):** the dependency scan also reads DLLs next to the `.exe`, because e.g.
  the Dolphin emulator imports `msvcp140.dll` through `Qt6Core.dll`, not from the `.exe` itself.
  `LOX_EXTRA_DEPS` forces verbs per app. There is also a manual "Install Visual C++ runtime" menu entry.

### Verified (locally on Windows, no Linux build yet)
- `just --fmt --check` passes; `shellcheck` is clean on `build.sh` and `lox-run`; both workflows parse as YAML; all files have LF line endings.
- `lox-run` was tested with stub `umu-run` / `wine` / `winetricks`:
  - prefix keys: `SomeApp_Setup_v2.1.0 (x64).exe` → `someapp`; a portable app → `dolphin-<hash>`; an exe inside a prefix → that prefix.
  - Dolphin-emulator layout (`Dolphin.exe` + `Qt6Core.dll` importing `MSVCP140.dll`) → `vcrun2022` installed on the 1st launch and skipped on the 2nd.
  - `.msi` with the wine runner → `wineboot`, `winetricks dxvk vkd3d`, `wine msiexec /i …`.

### NOT verified yet (needs the first real CI build + a VM)
- [ ] The image actually builds on GitHub runners (disk space, especially the nvidia variant).
- [ ] `dnf5 install wine` resolves cleanly on top of Bazzite (Terra repo vs Fedora packages).
- [ ] binfmt rule is active after boot: `cat /proc/sys/fs/binfmt_misc/lox-exe`.
- [ ] KDE picks `lox-run.desktop` as the default for `.exe` (check the canonical MIME name: `x-msdownload` vs `x-ms-dos-executable`).
- [ ] `umu-run msiexec /i x.msi`, `umu-run winecfg`, `umu-run cmd /c x.bat` work (umu may expect a real file path).
- [ ] `umu-run winetricks --gui` works. If not, open winetricks GUI with Proton's wine directly.
- [ ] Dolphin shows `.exe` icons: is `windowsexethumbnail` enabled by default, or does it need `[PreviewSettings]` in `/etc/xdg/kdeglobals`?
- [ ] `_SEPARATOR_` renders in the service menu submenu.

### Open problems / known gaps
- **No Kickoff/KRunner entries for Proton-installed apps yet.** Proton disables `winemenubuilder`,
  so installers don't create `.desktop` files. (The system Wine runner does create them.)
  → roadmap item 5.
- `LOX_EXTRA_DEPS` and auto deps are skipped for installers (they bring their own redists). This is fine
  for most apps, but means extra deps only install on the first launch of the installed app.
- The manual "Install VC++ runtime" action doesn't record into `.lox/deps.done`. That's harmless (the auto
  path would only reinstall it once).
- ~~`REPO_ORGANIZATION` placeholder~~: set to `JoshyMicMac`. Repo: https://github.com/JoshyMicMac/lox
- GHCR packages start **private**; they have to be made public once by hand (README → Building).
- binfmt `MZ` also matches .NET assemblies and DOS `.com` files. Both go to Wine, which is the intended behaviour.

---

## Roadmap

Order is a suggestion. Each item should stay a thin layer (config files + small scripts).

1. **First real build + VM test**: work through the "NOT verified" list above.
2. ~~**Kickoff/KRunner integration**~~: done, see the entry above. Still to do: verify it in a VM.
3. **"Lox Updater" (Proton/Wine + drivers)**: a small Plasma/Kirigami or Python-Qt app, or a
   `ujust` menu first:
   - Proton: list/pin GE-Proton versions (umu already handles "latest"), clear old ones.
   - Image: show `bootc status`, update, rollback.
   - Drivers: detect the GPU with `lspci`. If NVIDIA is found on the non-nvidia image, offer `bootc switch` to
     `lox-nvidia` (and back). That way "driver management" is just choosing an image, with nothing compiled here.
4. ~~**Windows-like defaults**~~ and 5. ~~**1440p blurry text**~~: first pass done (see above).
   Mouse feel: done with lox-mouse (exact Windows curve), see the evening entry. Still to do: a toggle in the future
   Lox settings app, and measuring other pointer-speed slider values.
6. ~~**Sandboxing (stretch)**~~: implemented as opt-in (see the "night" entry). Still to do: test it, then make it the default.
7. **Customization**: Lox wallpaper/theme/Kickoff icon. Keep Plasma's own settings as the
   customization story instead of building our own.
8. **Hybrid graphics**: Bazzite already provides switcheroo/PRIME support. Add a "Run on dedicated GPU" Dolphin
   action (`DRI_PRIME=1` / `__NV_PRIME_RENDER_OFFLOAD=1`), plus a per-app `app.conf` toggle.
9. Wi-Fi/Bluetooth: covered by Bazzite/Fedora firmware and NetworkManager/BlueZ. Nothing to add
   unless a VM or hardware test shows a gap.
