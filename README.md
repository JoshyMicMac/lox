# Lox

> Placeholder name. To rename, change `IMAGE_NAME` in `image-template.env`, the matrix in
> `.github/workflows/build.yml`, and the `lox` strings under `system_files/`.

A KDE Plasma desktop where Windows `.exe` files behave like native programs:

- **Double-click** an `.exe` or `.msi` in Dolphin and it runs.
- **`./app.exe`** in a terminal runs it (kernel `binfmt_misc`; the file needs `chmod +x` like any program).
- Each app automatically gets **its own Wine prefix**, with DXVK + VKD3D-Proton, and needed
  runtimes (Visual C++, d3dx9, PhysX) installed on first launch.
- Installed apps show up in the **app menu and KRunner**, and in **Lox Updater → Apps** (uninstall like Windows).
- Feels like Windows: **the exact Windows mouse acceleration curve**, Ctrl+Shift+Esc and a taskbar right-click
  **Task Manager** entry, Num Lock on, sharp text on fractional scaling.
- **Lox Updater**: Proton/Wine versions, graphics-driver advice (AMD/Intel vs NVIDIA edition), system update and rollback.

Lox is a **thin layer on top of [Bazzite](https://bazzite.gg)**, which is built on Fedora Atomic KDE (Kinoite) by
[Universal Blue](https://universal-blue.org). This repo started from
[`ublue-os/image-template`](https://github.com/ublue-os/image-template).

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│ Lox layer (this repo)                                                │
│   lox-run wrapper · binfmt rule · MIME defaults · Dolphin menu      │
│   lox-menu-sync · Lox Updater · lox-mouse · taskbar menu plugin     │
│   KDE defaults · + Fedora wine, icoutils, python3-pyqt6              │
├──────────────────────────────────────────────────────────────────────┤
│ Bazzite :stable, pinned  (bazzite / bazzite-nvidia-open)             │
│   gaming kernel, Mesa, NVIDIA drivers, Steam, gamescope, MangoHud,   │
│   umu-launcher, winetricks, hybrid-GPU support, Wi-Fi/Bluetooth      │
├──────────────────────────────────────────────────────────────────────┤
│ Fedora Atomic KDE (Kinoite) via ublue-os/kinoite-main                │
└──────────────────────────────────────────────────────────────────────┘
```

**Why Bazzite as the base, and not plain Kinoite?** Most of the "extras" (gaming kernel, drivers,
NVIDIA and hybrid graphics, Steam/gamescope, controller support, umu-launcher, winetricks) are
already maintained there. Building on it keeps this repo small, which is the whole point. To use
plain Kinoite instead, set `base_image` to `ghcr.io/ublue-os/kinoite-main:latest` and install
`umu-launcher` + `winetricks` in `build_files/build.sh`.

### How an `.exe` gets run

```
./setup.exe ──(binfmt_misc: MZ header)──┐
Dolphin double-click ──(MIME default)───┼──► /usr/bin/lox-run ──► umu-run + GE-Proton (default)
Dolphin right-click → "Windows app" ────┘          │           └─► wine (fallback runner)
                                                    ├─ picks prefix ~/.local/share/lox/prefixes/<key>
                                                    ├─ scans imports → winetricks vcrun2022/d3dx9/…
                                                    └─ logs to ~/.local/share/lox/logs/<key>.log
```

| Piece | File |
| --- | --- |
| Wrapper (prefix picking, dependencies, runners) | `system_files/usr/bin/lox-run` |
| Shell execution of `.exe` | `system_files/usr/lib/binfmt.d/lox-exe.conf` (Fedora's `wine.conf` is masked in `build.sh`) |
| Double-click association | `system_files/usr/share/applications/lox-run.desktop` + `/etc/xdg/mimeapps.list` merge in `build.sh` |
| Right-click menu | `system_files/usr/share/kio/servicemenus/lox-exe.desktop` |
| Kickoff/KRunner entries for installed apps | `system_files/usr/libexec/lox/lox-menu-sync` (turns the prefix's Start Menu `.lnk` files into `.desktop` files) |
| Defaults | `system_files/usr/share/lox/lox.conf` |
| Real `.exe` icons as thumbnails | `icoutils` + KDE's `windowsexethumbnail` plugin |
| Lox Updater (Proton versions, drivers, system update/rollback) | `system_files/usr/lib/lox/updater/`, menu entry "Lox Updater" |
| Windows mouse acceleration | `src/lox-mouse/` (service), `tools/winmouse/` (measurements + reference model) |
| Taskbar right-click → Task Manager | `src/lox-taskbarmenu/` (Plasma plugin, built against the image's Plasma) |
| KDE defaults (shortcuts, Num Lock, text, mouse) | `build_files/kde-defaults.sh` (merged into `/etc/xdg`) |
| Sandbox | `sandbox_cmd` in `lox-run` (bubblewrap) |

**Prefix keys.** Installers (`*setup*.exe`, `*install*.exe`, `.msi`) are keyed by product name, so
`SomeApp-Setup-2.1.exe` and `SomeApp-Setup-2.2.exe` share the prefix `someapp`. Anything run from
inside a prefix (the installed app) reuses that prefix. Portable apps get `name-<hash of folder>`.

**Runners.** `proton` (default) = latest GE-Proton downloaded and updated by `umu-launcher`; DXVK and
VKD3D-Proton are included. `wine` = Fedora's system Wine with DXVK/VKD3D-Proton added through
winetricks. Neither is compiled here.

**Dependencies.** On first launch `lox-run` scans the `.exe` and the DLLs next to it for imports
(`vcruntime140.dll`, `msvcp140.dll`, `d3dx9_*.dll`, `PhysXLoader.dll`, …) and installs the matching
winetricks verb once per prefix. You can also add verbs yourself with `LOX_EXTRA_DEPS` in the
app's settings, or use right-click → *Install Visual C++ runtime* / *Install components*.

### Per-app and global settings

- Right-click an `.exe` → **Windows app (Lox) → App settings…** opens `<prefix>/.lox/app.conf`.
- User defaults: `~/.config/lox/lox.conf`. Admin defaults: `/etc/lox/lox.conf`.
- `lox-run --help` lists every option.

### Windows mouse acceleration (`lox-mouse`)

The mouse moves exactly like Windows 10/11 with "Enhance pointer precision" on (default settings).
The algorithm was measured on a real Windows 11 PC (`tools/winmouse/`). The resulting model reproduces all
122 recorded runs pixel for pixel, and the C implementation matches that model on 26,400 test reports
(the test runs in every image build).

- `lox-mouse.service` (root) grabs each physical mouse, applies the Windows curve, and sends the result
  through a virtual mouse "Lox Windows Pointer" that KDE keeps at flat 1:1.
- While a fullscreen window is focused (games), motion is raw 1:1, like Windows games using raw input
  (KWin script `lox-mouse-raw`). Manual switch: `/usr/libexec/lox/lox-mouse ctl raw|windows|status`.
- Turn it off and go back to KDE's own acceleration: `sudo systemctl disable --now lox-mouse`.

### Sandbox (optional, off by default for now)

`LOX_SANDBOX=1` (globally in `~/.config/lox/lox.conf`, per app in App settings, or right-click → *Run in
sandbox*) runs the program in bubblewrap. Inside, the home folder is empty except for the app's prefix, the
program's own folder, your user folders (Desktop, Documents, Downloads, Music, Pictures, Videos), Proton and
fonts. SSH keys, browser profiles and other apps' data are invisible. The session D-Bus is hidden too, because a
program could otherwise ask systemd to run commands outside the sandbox. Display and sound still work, and so does
the network. Limit: X11 (XWayland) apps can still see other X11 windows. Extra folders: `LOX_SANDBOX_ALLOW`.

### Updates and rollback

> **Currently frozen:** both base images are pinned by digest to the Bazzite build of 2026-12-10, so
> kernel, driver, Mesa and KDE updates are **off** until the pin is removed in `build.yml`.

- `.github/workflows/build.yml` rebuilds both images **daily**. Normally the base is Bazzite `:stable`, so
  kernel, Mesa, KDE, driver and security updates arrive with no commits here. While the base is pinned (see
  above), the daily builds only carry Lox's own changes.
- Installed systems update atomically (Lox Updater → System, Bazzite's updater, or `sudo bootc upgrade`) and can
  **roll back** with Lox Updater, `sudo bootc rollback`, or by picking the previous entry in the boot menu.
- GE-Proton updates itself through umu-launcher, independently of the image. Lox Updater cleans up the old
  versions umu leaves behind.

## Known limits (by design, not bugs)

These don't work under Wine/Proton, and Lox doesn't try to fix them:

- Games with **kernel-level anti-cheat** (Valorant/Vanguard, FACEIT, some EAC/BattlEye titles whose developers did not enable Linux support).
- **Windows drivers** (printer/scanner/VPN/USB device drivers, kernel modules).
- Heavy commercial suites such as recent **Adobe Creative Cloud** and **Microsoft Office 365**.
- Apps needing real **.NET Framework** may need `LOX_DOTNET=1` in their settings (slow first install).

Check [ProtonDB](https://www.protondb.com) and [WineHQ AppDB](https://appdb.winehq.org) for a specific app.

---

## Building

### In GitHub Actions (the normal way)

1. Push this repo to GitHub (default branch `main`). Set `REPO_ORGANIZATION` in `image-template.env` to your username.
2. *Build container image* runs on every push and daily, and pushes
   `ghcr.io/<you>/lox:latest` and `ghcr.io/<you>/lox-nvidia:latest`.
3. The packages inherit the repo's visibility (public here). For a private repo, set **Packages → lox →
   Package settings → visibility** to Public, or `bootc switch` on other machines can't pull it.
4. Run *Build disk images* manually (Actions tab → *Run workflow*, pick the variant). It produces a
   `qcow2` disk and an installer ISO as job artifacts (kept 7 days).

#### Image signing (recommended before anyone else uses it)

Signing is skipped until a `SIGNING_SECRET` secret exists. To turn it on, follow the
[template's signing steps](https://github.com/ublue-os/image-template#container-signing):
`cosign generate-key-pair`, add `cosign.key` as the repo secret `SIGNING_SECRET`, and commit
`cosign.pub`. **Never commit `cosign.key`** (it is in `.gitignore`).

### Locally (Linux machine or VM with podman + just)

```bash
just build                 # container image -> localhost/lox:latest
just build-qcow2           # bootable qcow2 in ./output
just build-iso             # installer ISO in ./output
```

## Testing in a VM from Windows 11

A VM tests **integration**: double-click, binfmt, prefixes, dependency installs. It does **not**
test gaming performance: Hyper-V and VirtualBox have no real Vulkan GPU, so DXVK titles will be
slow or fail. Test those on real hardware (see *Test on real hardware* below).

### Getting Lox into a VM: install Bazzite, then switch

Lox doesn't have its own installer ISO yet (see PROJECT_LOG). Lox is built on Bazzite, so the reliable route is:

1. Download the **official Bazzite ISO** from [bazzite.gg](https://bazzite.gg): Desktop, KDE Plasma, AMD/Intel
   graphics (no NVIDIA in a VM).
2. Create the VM (Hyper-V or VirtualBox, below) and install Bazzite from that ISO.
3. After the first restart, **don't log in to the desktop yet.** At the login screen, open a text console with
   **Ctrl+Alt+F3** (VirtualBox: **Right Ctrl+F3**), log in there, and run:

   ```bash
   sudo bootc switch ghcr.io/joshymicmac/lox:latest
   sudo systemctl reboot
   ```

   Why before the first desktop login: some Lox defaults (no Steam autostart, the taskbar Task Manager entry)
   only apply to desktop profiles that are created on Lox. Already logged in? Switch from Konsole instead, then
   test with a new user (System Settings → Users).
4. After the reboot, `bootc status` shows `ghcr.io/joshymicmac/lox:latest`. From now on updates and rollback
   work as on any Lox install. To go back: `sudo bootc switch ghcr.io/ublue-os/bazzite:stable`.

The VM settings below work for the Bazzite ISO. The qcow2 disk from *Build disk images* is an alternative
(see "Using the qcow2").

### Hyper-V
1. Enable Hyper-V (`optionalfeatures` → Hyper-V) and reboot.
2. Hyper-V Manager → New VM → **Generation 2**, 8 GB RAM (no dynamic memory), 64 GB disk, Default Switch.
3. VM Settings → Security → **turn off Secure Boot** (or choose the *Microsoft UEFI Certificate Authority* template).
4. Give it 4 virtual CPUs, attach the ISO as DVD, boot, install.
5. Hyper-V's default console is small and laggy. Install, then use *Enhanced session* or connect via RDP/SSH.

### VirtualBox
1. New VM, type *Linux / Fedora (64-bit)*, 8 GB RAM, 4 CPUs, 64 GB disk.
2. System → **Enable EFI**. Display → VMSVGA, 128 MB video memory (3D acceleration off for now).
3. Attach the ISO, boot, install.

### Using the qcow2 instead of installing
Convert it with QEMU's `qemu-img` (installable on Windows):

```powershell
qemu-img convert -O vhdx disk.qcow2 lox.vhdx   # Hyper-V Gen 2 (Secure Boot off)
qemu-img convert -O vdi  disk.qcow2 lox.vdi    # VirtualBox (Enable EFI)
```

### Test checklist (in the VM)

The first Proton launch downloads the Steam Runtime and GE-Proton (about 1 GB), so the VM needs internet
and the first start is slow. When something fails, the log is `~/.local/share/lox/logs/<app>.log`.

```bash
cat /proc/sys/fs/binfmt_misc/lox-exe              # "enabled" + interpreter /usr/bin/lox-run
xdg-mime query default application/x-msdownload   # lox-run.desktop
systemctl status lox-mouse                        # active (in a VM it finds no relative mouse: expected)
cat /usr/share/lox/image-info                     # base image (pinned digest)
```

**Windows apps**
1. Download a small installer (7-Zip or Notepad++) and double-click it in Dolphin. It should install, and a
   notification "Added to the app menu" should appear. Then find it in Kickoff and KRunner and start it from there.
2. In a terminal: `chmod +x app.exe && ./app.exe`.
3. An app that needs the VC++ runtime (the Dolphin emulator's Windows build): the first launch shows
   "Installing vcrun2022".
4. Dolphin shows the program's own icon as the thumbnail.
5. Right-click an `.exe` → *Windows app (Lox)*: try *Run in sandbox*. The app should work and see Documents/Downloads.
   From a Wine command prompt (`lox-run --sandbox -- …/cmd.exe`, or `wine cmd`), `dir Z:\home\<you>\.ssh` should fail.

**Lox Updater** (menu → Lox Updater)
6. *Apps*: the installed app is listed by its real name. *Uninstall…* runs its uninstaller and the menu entry goes away.
7. *Proton & Wine*: *Check for updates*, then try *Install another version…* with an older GE-Proton, then *Clean up*.
8. *Graphics drivers*: shows the VM's virtual GPU and says it's a virtual machine.
9. *System*: shows the edition and the "base is frozen" note. *Check for and install updates* asks for your password.

**Desktop**
10. Right-click an empty part of the taskbar: **Task Manager** is at the top and opens System Monitor.
    Ctrl+Shift+Esc opens it too.
11. Num Lock is on after login. With 125% scaling, text in a Windows app is sharp and correctly sized.

**Mouse (real hardware only):** Hyper-V/VirtualBox mice are absolute tablets, so `lox-mouse` ignores them. On a
real PC: System Settings → Mouse lists "Lox Windows Pointer", the pointer feels like Windows, and in a fullscreen
game `/usr/libexec/lox/lox-mouse ctl status` says `raw`.

### Test on real hardware without reinstalling
On any existing Bazzite/Bluefin/Aurora install you can switch to Lox, and back, atomically:

```bash
sudo bootc switch ghcr.io/<you>/lox:latest          # or lox-nvidia
sudo bootc switch ghcr.io/ublue-os/bazzite:stable   # go back
```

## Repo layout

```
Containerfile               build stages (lox-mouse, Plasma plugin) + base image + runs build.sh
build_files/build.sh        packages, binfmt mask, MIME merge, services, plugin install
build_files/kde-defaults.sh Windows-like KDE defaults (kwriteconfig6 into /etc/xdg)
system_files/               copied 1:1 into / of the image (lox-run, Lox Updater, services, menus)
src/lox-mouse/              Windows pointer acceleration service (C) + golden test
src/lox-taskbarmenu/        taskbar right-click menu with Task Manager (C++ Plasma plugin)
tools/winmouse/             Windows measurement scripts, data and reference model
tests/                      Lox Updater backend tests (run in CI)
disk_config/                bootc-image-builder configs (qcow2, ISO)
.github/workflows/          image build (daily) + disk/ISO build (manual)
Justfile                    local build helpers (from the ublue template)
PROJECT_LOG.md              progress, decisions, open problems
```
