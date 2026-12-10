# Lox: project log

Newest entries first. Each session: what changed, what was decided, and what is still open.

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

### NOT verified yet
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
4. **Windows-like defaults** (config files only, in `/etc/xdg`):
   - Task manager: Plasma System Monitor on Ctrl+Shift+Esc (`kglobalshortcutsrc`).
   - Startup apps: point users at System Settings → Autostart; maybe a "Startup apps" entry.
   - Mouse: libinput accel profile `adaptive` (closest to Windows "Enhance pointer precision"), pointer speed default.
   - Bottom taskbar, Windows-style keyboard shortcuts (Win+E → Dolphin, Win+D, Win+L).
5. **1440p blurry text**: ship `/etc/xdg/kwinrc` `[Xwayland] XwaylandClientsScale=true` ("apply
   scaling themselves") and font defaults (`kdeglobals`: hintslight, RGB subpixel). For Wine apps
   under scaling, set the prefix DPI (`LogPixels`) from the KDE scale factor in `lox-run`.
6. **Sandboxing (stretch)**: run prefixes under `bwrap` with only the prefix, the app's folder and
   `~/Downloads` visible. Opt-out per app in `app.conf`. Needs care with umu's pressure-vessel (already
   a container; check for nested-namespace issues).
7. **Customization**: Lox wallpaper/theme/Kickoff icon. Keep Plasma's own settings as the
   customization story instead of building our own.
8. **Hybrid graphics**: Bazzite already provides switcheroo/PRIME support. Add a "Run on dedicated GPU" Dolphin
   action (`DRI_PRIME=1` / `__NV_PRIME_RENDER_OFFLOAD=1`), plus a per-app `app.conf` toggle.
9. Wi-Fi/Bluetooth: covered by Bazzite/Fedora firmware and NetworkManager/BlueZ. Nothing to add
   unless a VM or hardware test shows a gap.
