# Development

Lox is a container image built on top of Bazzite (`bazzite`, `bazzite-nvidia-open` and `bazzite-deck`). The repo started from
[`ublue-os/image-template`](https://github.com/ublue-os/image-template). Changes are kept few so that most maintenance
stays with Bazzite.

## Repo layout

```
Containerfile               build stages (lox-mouse, Plasma plugin) + base image + runs build.sh
build_files/build.sh        packages, binfmt mask, MIME merge, services, plugin install
build_files/remove-apps.sh  removes Lutris and the Bazzite-branded apps
build_files/deck.sh         lox-deck only: desktop instead of Game Mode, no lox-mouse
build_files/branding.sh     Lox name, logo, wallpaper, boot splash
build_files/kde-defaults.sh Windows-like KDE defaults (kwriteconfig6 into /etc/xdg)
system_files/               copied 1:1 into / of the image (lox-run, Lox Updater, services, menus)
src/lox-mouse/              Windows pointer acceleration service (C) + golden test
src/lox-taskbarmenu/        taskbar right-click menu with Task Manager (C++ Plasma plugin)
tools/winmouse/             Windows measurement scripts, data and reference model
tests/                      Lox Updater backend tests (run in CI)
installer/                  live/installer image for the ISO (adapted from Bazzite)
disk_config/                bootc-image-builder config (qcow2, currently not working)
.github/workflows/          image build (daily) + installer ISO (manual)
Justfile                    local build helpers (from the ublue template)
PROJECT_LOG.md              progress, decisions, open problems
```

## How an `.exe` gets run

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

## Settings

Later files override earlier ones: `/usr/share/lox/lox.conf`, `/etc/lox/lox.conf`, `~/.config/lox/lox.conf`,
`<prefix>/.lox/app.conf` (per program). Programs that need the real .NET Framework may need `LOX_DOTNET=1`.

## Sandbox

`lox-run` starts programs in bubblewrap (`LOX_SANDBOX=1`, the default). Inside, the home folder is empty except for the
program's prefix and folder, the user folders, Proton and fonts. The session D-Bus is hidden too, because a program
could use it to start commands outside the sandbox. `LOX_SANDBOX_ALLOW` adds folders.

This is not complete isolation: programs have network access, can change files in the user folders, and can see other
X11 windows.

## Mouse acceleration

`lox-mouse.service` (root) reads each physical mouse, applies the curve, and outputs through a virtual mouse that KDE
keeps at 1:1. The model reproduces 122 runs recorded on one Windows 11 PC with default settings (`tools/winmouse/`),
and the C code is checked against the model in every image build. It has not been tried with a physical mouse on Lox.

Fullscreen windows get unaccelerated movement (KWin script `lox-mouse-raw`).

```bash
/usr/libexec/lox/lox-mouse ctl status            # or: raw, windows
sudo systemctl disable --now lox-mouse           # use KDE's own acceleration
```

## Lox Performance (Steam Deck)

`lox-performance` is a window plus a tray process (`lox-performance --tray`, started at login). Only the tray changes
hardware settings: the window saves `~/.config/lox/performance.json`, the tray notices and applies it. Every 3 seconds
the tray looks at the running programs; if one has its own settings, those apply until it closes.

- Power limit, GPU clock, CPU governor and battery charge limit go through Valve's `steamos-manager` (session D-Bus,
  via `busctl`). Its device file sets the Deck's limits, so Lox can't exceed them.
- SMT, active CPU threads and boost are read from sysfs and changed by `/usr/libexec/lox/lox-cpu-control` through
  pkexec. The polkit action `org.lox.cpu-control` allows this without a password for the person at the computer.
  Bazzite turns PowerStation off on Valve hardware, so Lox doesn't use it.
- Menu and autostart entries have `TryExec=steamosctl`, so they only appear on lox-deck.
- `tests/test_performance_backend.py` fakes steamos-manager and a Deck-like `/sys`, and runs the real helper script.

## Builds

- `build.yml` builds both images on every push and daily, and publishes them to `ghcr.io/joshymicmac`.
- `build-iso.yml` builds an installer ISO from the published image. Start it by hand; it takes about 30 minutes.
- The base is pinned by digest in `build.yml` and `image-template.env`. Remove the pin in both to follow Bazzite's
  stable releases again.
- Image signing is skipped until a `SIGNING_SECRET` secret exists. See the
  [template's instructions](https://github.com/ublue-os/image-template#container-signing). Never commit `cosign.key`.
- `just build` builds the container image on a Linux machine with podman and just.

To build a fork, set `REPO_ORGANIZATION` in `image-template.env`. To rename it, also change `IMAGE_NAME`, the matrix in
`build.yml`, and the `lox` names under `system_files/`.

## Testing in a VM

A VM has no real GPU, so it can't be used to judge gaming.

**VirtualBox:** Linux / Fedora (64-bit), 8 GB RAM, 4 CPUs, 64 GB disk, EFI on, VMSVGA with 128 MB video memory.

**Hyper-V (not tested):** Generation 2, 8 GB fixed memory, 4 CPUs, 64 GB disk, Secure Boot off.

### Checklist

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
5. Right-click an `.exe` → *Windows app (Lox)*: the app should work and see Documents/Downloads.
   From a Wine command prompt (`lox-run --sandbox -- …/cmd.exe`), `dir Z:\home\<you>\.ssh` should fail.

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
