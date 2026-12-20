#!/bin/bash
# Lox build script. Runs once inside the image build (see Containerfile).
# Keep this small: everything that is "just a file" belongs in system_files/.

set -ouex pipefail

# Copy the contents of system_files/ of the git repo to /
cp -avf "/ctx/system_files"/. /

# The repo may be checked out on Windows, where git does not keep the exec bit.
chmod 0755 /usr/bin/lox-run /usr/bin/lox-updater /usr/libexec/lox/lox-menu-sync

# Windows pointer acceleration service (built in the Containerfile's lox-mouse-build stage)
install -m 0755 /ctx/bin/lox-mouse /usr/libexec/lox/lox-mouse
systemctl enable lox-mouse.service

### Packages
# - wine:     Fedora's system Wine. Fallback runner + the plain `wine` command.
#             (The default runner is GE-Proton via umu-launcher, already in Bazzite.)
# - icoutils: lets Dolphin's windowsexethumbnail plugin show real .exe icons.
# - python3-pyqt6: the Lox Updater window.
dnf5 install -y \
    wine \
    icoutils \
    python3-pyqt6

### Image info (read by Lox Updater, e.g. to show that the base is frozen)
mkdir -p /usr/share/lox
printf 'BASE_IMAGE=%s\nBUILD_DATE=%s\n' "${BASE_IMAGE:-unknown}" "$(date -u +%Y-%m-%d)" >/usr/share/lox/image-info

### Desktop only: no Bazzite login extras
# Lox boots to a plain KDE desktop. Steam stays installed but no longer starts
# at login, and the Bazzite welcome app / announcement popup are removed.
rm -f \
    /etc/skel/.config/autostart/steam.desktop \
    /etc/skel/.config/autostart/bazzite-portal.desktop \
    /etc/xdg/autostart/bazzite-announcement.desktop

### Remove Lutris, Bazzite Portal, Bazzite Updater and other Bazzite-named apps
/ctx/remove-apps.sh

### Steam Deck edition: desktop only
if [[ ${IMAGE_NAME:-lox} == lox-deck ]]; then
    /ctx/deck.sh
fi

### Taskbar right-click menu with "Task Manager" (plugin built in the Containerfile)
# New panels use it instead of Plasma's standard panel menu (same entries + Task Manager).
if [[ -n "$(find /ctx/plasma -name 'org.kde.lox.taskbarmenu.so' -print -quit)" ]]; then
    cp -a /ctx/plasma/. /
    sed -i '/^\[Panel\]\[ContainmentActions\]/,/^\[/ s/^RightButton;NoModifier=org\.kde\.contextmenu$/RightButton;NoModifier=org.kde.lox.taskbarmenu/' \
        /usr/share/plasma/shells/org.kde.plasma.desktop/contents/defaults
    grep -A2 '^\[Panel\]\[ContainmentActions\]' /usr/share/plasma/shells/org.kde.plasma.desktop/contents/defaults
else
    echo "WARNING: lox-taskbarmenu plugin not built; keeping Plasma's standard panel menu"
fi

### KDE defaults (Windows-like behaviour, sharp text on fractional scaling)
/ctx/kde-defaults.sh

### Privacy: no usage counting
# Fedora's anonymous install counter. Masked, because presets would enable it again.
systemctl mask rpm-ostree-countme.timer
# Homebrew (from Bazzite) reports usage statistics unless told not to.
mkdir -p /etc/homebrew
echo 'HOMEBREW_NO_ANALYTICS=1' >>/etc/homebrew/brew.env

### binfmt_misc
# Fedora's wine-systemd subpackage registers MZ files to /usr/bin/wine.
# Mask it so our rule (/usr/lib/binfmt.d/lox-exe.conf -> lox-run) is the only one.
mkdir -p /etc/binfmt.d
ln -sf /dev/null /etc/binfmt.d/wine.conf

### File associations: Windows programs open with lox-run.desktop
# Bazzite already ships /etc/xdg/mimeapps.list, so merge into it instead of replacing it.
MIMEAPPS=/etc/xdg/mimeapps.list
LOX_MIME_TYPES=(
    application/x-ms-dos-executable
    application/x-msdownload
    application/vnd.microsoft.portable-executable
    application/x-msi
    application/x-ms-shortcut
)
touch "${MIMEAPPS}"
grep -q '^\[Default Applications\]' "${MIMEAPPS}" || printf '[Default Applications]\n' >>"${MIMEAPPS}"
for mime in "${LOX_MIME_TYPES[@]}"; do
    sed -i "\|^${mime}=|d" "${MIMEAPPS}"
    sed -i "/^\[Default Applications\]/a ${mime}=lox-run.desktop" "${MIMEAPPS}"
done
cat "${MIMEAPPS}"

if command -v update-desktop-database >/dev/null; then
    update-desktop-database /usr/share/applications
fi

### Branding: Lox instead of Bazzite (name, logo, links, boot splash). Last, because it rebuilds the initramfs.
/ctx/branding.sh
