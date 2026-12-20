# Lox

Lox is a KDE Plasma Linux desktop set up to run Windows programs. Opening an `.exe` or `.msi` runs it through
Proton, without setting up Wine first.

It is [Bazzite](https://bazzite.gg) with extra software and different defaults, not a distribution written from
scratch. The kernel, drivers, KDE and most packages come from Bazzite and Fedora. Lox is not affiliated with either.

## Status

Early and experimental, maintained by one person.

- Tested in VirtualBox only: installing from the ISO, updating, and installing, running and removing a few Windows
  programs.
- Not tested yet: real PCs, gaming performance, the NVIDIA and Steam Deck editions, laptops with two GPUs, Secure Boot
  and dual boot.
- The images are not signed.
- The base system is pinned to the Bazzite build of 2026-12-10. Until that changes, updates only bring changes to Lox
  itself, **not new kernels, drivers or Fedora security fixes**.

## What Lox adds to Bazzite

- **Windows programs:** `.exe` and `.msi` files open from the file manager or the terminal. Each program gets its own
  Wine prefix (a separate Windows environment), and installed programs appear in the app menu.
- **Common runtimes:** Visual C++, d3dx9 and PhysX are installed when a program needs them.
- **Sandbox:** Windows programs can see their own files and your user folders (Desktop, Documents, Downloads, Music,
  Pictures, Videos), not the rest of your home folder. They do have network access. It can be turned off per program.
- **Lox Updater:** updates or rolls back the system, manages Proton versions, uninstalls Windows programs.
- **Mouse acceleration:** modelled on measurements of Windows 11's default setting. Not tried on a real PC yet.
- **Lox Performance (Steam Deck):** Battery saver, Balanced and Max performance modes, or your own power limit, GPU
  clock, CPU threads, SMT, boost and governor. Programs such as emulators can get their own settings, which switch on
  while they run. Stays within Valve's limits (3–15 W, GPU up to 1600 MHz). Also a battery charge limit.
- **Desktop defaults:** Task Manager in the taskbar's right-click menu and on Ctrl+Shift+Esc, and Num Lock on at login.

Removed from Bazzite: Lutris (still in the app store), Bazzite Portal, Bazzite Updater, Steam starting at login, and
the Fedora and Homebrew usage counters. Steam is still included.

## What doesn't work

- Games whose anti-cheat doesn't support Linux, such as Valorant.
- Windows drivers, including those for printers, VPNs and USB devices.
- Recent versions of Adobe Creative Cloud and Microsoft Office.

Other programs may fail too. [ProtonDB](https://www.protondb.com) and [WineHQ AppDB](https://appdb.winehq.org) list
what works for others.

## Install

There are three editions: `lox` for AMD and Intel graphics, `lox-nvidia` for NVIDIA GTX 16 / RTX 20 or newer, and
`lox-deck` for the Steam Deck (LCD and OLED). The Deck edition starts in the desktop, never in Game Mode. Steam still
starts quietly at login there, because it makes the trackpads and buttons work as a mouse and keyboard.

Installing can erase the disk you choose. Back up first.

**From the ISO**

1. Open [Build installer ISO](https://github.com/JoshyMicMac/lox/actions/workflows/build-iso.yml), pick the latest
   successful run and download the artifact for your edition. You need to be signed in to GitHub, and files are
   deleted after 14 days.
2. Unzip it and check the ISO against the `-CHECKSUM` file.
3. Write it to a USB stick of 16 GB or more, for example with Fedora Media Writer, and start the PC from it.
4. Choose **Install Lox** in the welcome window, or open **Install to Hard Drive** on the desktop.

With Secure Boot on, the first start should show a blue screen. Choose Enroll MOK → Continue → Yes and enter
`universalblue`.

**From an existing Bazzite install**

```bash
sudo bootc switch ghcr.io/joshymicmac/lox:latest     # or lox-nvidia:latest
```

Restart afterwards. To go back: `sudo bootc switch ghcr.io/ublue-os/bazzite:stable` (or the Bazzite image you used).

## Use

- **Program settings:** right-click an `.exe` → Windows app (Lox) → App settings.
- **All options:** `lox-run --help`
- **Logs:** `~/.local/share/lox/logs/`
- **Undo an update:** Lox Updater → System, or pick the previous entry in the boot menu.

The first Windows program you open downloads about 1 GB (Proton and its runtime), so it takes a while to start.

Report problems in [Issues](https://github.com/JoshyMicMac/lox/issues) and include the program's log.

## More

- [docs/development.md](docs/development.md): how it works, building, testing
- [PROJECT_LOG.md](PROJECT_LOG.md): what was changed and tested, and known problems

Built on [Bazzite](https://bazzite.gg), [Universal Blue](https://universal-blue.org),
[Fedora](https://fedoraproject.org), [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) and
[GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom). Licensed under [Apache 2.0](LICENSE).
