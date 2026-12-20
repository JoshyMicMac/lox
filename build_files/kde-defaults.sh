#!/bin/bash
# Lox KDE defaults: Windows-like behaviour + sharp text on fractional scaling.
# Written key by key into /etc/xdg with kwriteconfig6, so we merge with whatever
# Fedora/Bazzite set instead of replacing whole files. Users' own settings in
# ~/.config always win, and everything here is changeable in System Settings.

set -ouex pipefail

kset() { # kset FILE GROUP[/SUBGROUP] KEY VALUE
    local file=$1 groups=$2 key=$3 value=$4 g
    local -a args=(--file "/etc/xdg/${file}")
    IFS=/ read -ra gs <<<"${groups}"
    for g in "${gs[@]}"; do args+=(--group "$g"); done
    kwriteconfig6 "${args[@]}" --key "${key}" "${value}"
}

### Windows-like behaviour
# Task Manager: Ctrl+Shift+Esc opens Plasma System Monitor (Ctrl+Esc keeps working).
kset kglobalshortcutsrc "services/org.kde.plasma-systemmonitor.desktop" _launch $'Ctrl+Shift+Esc\tCtrl+Esc'
# Num Lock on at login, like Windows (0 = on, 1 = off, 2 = leave alone).
kset kcminputrc Keyboard NumLock 0
# Plasma 6 already matches Windows here, so these are left at KDE defaults:
#   Meta+E Dolphin, Meta+D show desktop, Meta+L lock, Alt+Tab, Alt+F4,
#   double-click to open, bottom taskbar, min/max/close on the right.
# Mouse: lox-mouse.service applies the real Windows curve and sends motion through
# the virtual device "Lox Windows Pointer" (USB id 1209:0001 = 4617:1). KWin must
# not accelerate it a second time: flat profile, speed 0 (= exactly 1:1).
kset kcminputrc "Libinput/4617/1/Lox Windows Pointer" PointerAccelerationProfile 1
kset kcminputrc "Libinput/4617/1/Lox Windows Pointer" PointerAcceleration 0
# Raw 1:1 motion while a fullscreen window is focused (games), like Windows raw input.
kset kwinrc Plugins lox-mouse-rawEnabled true

### Lock screen wallpaper (the desktop and login screen are set in branding.sh)
kset kscreenlockerrc "Greeter/Wallpaper/org.kde.image/General" Image "file:///usr/share/wallpapers/Lox/contents/images/3840x2160.jpg"

### Sharp text at 1440p with fractional scaling (e.g. 125%)
# X11 apps (incl. Wine/Proton games and Electron apps on XWayland) render at the
# real resolution instead of being upscaled (the main cause of blurry text).
kset kwinrc Xwayland XwaylandClientsScale true
# Subpixel (RGB) antialiasing + slight hinting, like Windows ClearType.
# On OLED panels with odd subpixel layouts, switch to "None" in System Settings -> Text & Fonts.
kset kdeglobals General XftAntialias true
kset kdeglobals General XftHintStyle hintslight
kset kdeglobals General XftSubPixel rgb
# Same for non-KDE apps (GTK, Electron) via fontconfig.
for conf in 10-sub-pixel-rgb.conf 11-lcdfilter-default.conf; do
    if [[ -f "/usr/share/fontconfig/conf.avail/${conf}" ]]; then
        ln -sf "/usr/share/fontconfig/conf.avail/${conf}" "/etc/fonts/conf.d/${conf}"
    fi
done

cat /etc/xdg/kglobalshortcutsrc /etc/xdg/kcminputrc /etc/xdg/kwinrc /etc/xdg/kdeglobals
