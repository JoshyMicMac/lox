#!/bin/bash
# Remove the Bazzite-branded apps and text. Lox Updater replaces Bazzite Updater;
# everything Bazzite Portal offers is still available as `ujust` commands.

set -ouex pipefail

### Bazzite Portal (and its search plugin) and Bazzite Updater
PKGS=()
for p in bazzite-portal krunner-yafti bazzite-updater; do
    if rpm -q "$p" >/dev/null; then PKGS+=("$p"); fi
done
if ((${#PKGS[@]})); then
    dnf5 remove -y --no-autoremove "${PKGS[@]}"
fi
# The recipe that added Bazzite Updater to Steam. Emptied, not deleted: the main justfile imports it.
RECIPE=/usr/share/ublue-os/just/93-bazzite-update.just
if [[ -f $RECIPE ]]; then echo "# Bazzite Updater is not part of Lox" >"$RECIPE"; fi

### Menu entries for Bazzite's manual and forum
rm -f /usr/share/applications/bazzite-documentation.desktop /usr/share/applications/discourse.desktop
rm -rf /usr/share/ublue-os/docs

### Taskbar: no Portal pin (existing users: updates/lox-unpin-portal.js)
for f in /usr/share/plasma/layout-templates/org.kde.plasma.desktop.defaultPanel/contents/layout.js \
    /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/bazzite-pins.js; do
    if [[ -f $f ]]; then sed -i '/applications:io\.github\.ublue_os\.yafti_gtk\.desktop/d' "$f"; fi
done

### Terminal welcome banner: Lox tips instead of Bazzite's tips and promotions
MOTD=/usr/share/ublue-os/motd
rm -rf "${MOTD:?}/tips"
mkdir -p "$MOTD/tips/sv"
cp /usr/share/lox/tips.md "$MOTD/tips/lox.md"
cp /usr/share/lox/tips.md "$MOTD/tips/sv/lox.md"
cp "$MOTD/template.md" "$MOTD/template.sv.md"

### Sender name of the "unsupported file system" notification
NTFS=/usr/libexec/ntfs-exfat-monitor-script
if [[ -f $NTFS ]]; then sed -i 's/^sender="Bazzite"$/sender="Lox"/' "$NTFS"; fi

# Shows up in the build log if a base update brings a new Bazzite-named app.
if grep -lE '^Name(\[.*\])?=.*Bazzite' /usr/share/applications/*.desktop; then
    echo "::warning::A menu entry is still named Bazzite (see above)"
fi
