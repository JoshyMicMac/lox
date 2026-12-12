#!/bin/bash
# Turns the Lox image into a live desktop with the Fedora (Anaconda) installer.
# Adapted from Bazzite's installer/build.sh and hooks (Apache-2.0).
# Only ever runs inside the container build (see Containerfile).
set -euxo pipefail
: "${PAYLOAD:?}"
[[ -f /src/iso.yaml ]] || { echo "run this through the Containerfile" >&2; exit 1; }

mkdir -p "$(realpath /root)"
# flatpak's bwrap writes to /proc/sys/user/max_user_namespaces
mount -o remount,rw /proc/sys

### Apps every install gets (Lox/Bazzite images contain no browser, viewer, ...)
curl --retry 3 -fsSLo /etc/flatpak/remotes.d/flathub.flatpakrepo https://dl.flathub.org/repo/flathub.flatpakrepo
xargs -r flatpak install -y --noninteractive </src/flatpaks

### The image that will be installed
podman pull "$PAYLOAD"

cp -a /src/system_files/. /
chmod 0755 /usr/bin/lox-live-welcome /usr/libexec/ublue-motd
echo "$PAYLOAD" >/usr/share/lox/live-payload

### Fedora's own signed kernel for the live system, so the ISO boots with Secure Boot on
dnf -y versionlock clear
kernel_pkgs=(kernel kernel-core kernel-devel kernel-devel-matched kernel-modules kernel-modules-core kernel-modules-extra)
dnf --setopt=protect_running_kernel=False -y remove "${kernel_pkgs[@]}"
find /usr/lib/modules -mindepth 1 -delete
dnf -y --repo fedora,updates --setopt=tsflags=noscripts install kernel kernel-core
kernel=$(find /usr/lib/modules -mindepth 1 -maxdepth 1 -type d -printf '%f\n')
depmod "$kernel"

dnf -y install dracut-live
DRACUT_NO_XATTR=1 dracut --force --reproducible --no-hostonly \
    --add "dmsquash-live dmsquash-live-autooverlay" \
    "/usr/lib/modules/${kernel}/initramfs.img" "$kernel"

### Live session (auto-login) + installer
dnf -y install livesys-scripts
sed -i 's/^livesys_session=.*/livesys_session=kde/' /etc/sysconfig/livesys
systemctl enable livesys.service livesys-late.service
dnf -y install --enable-repo=fedora-cisco-openh264 --allowerasing \
    firefox anaconda-live libblockdev-{btrfs,lvm,dm} udisks2-btrfs gparted
dnf -y install --setopt=install_weak_deps=0 yad
mkdir -p /var/lib/rpm-state # needed by the Anaconda web UI

# What to install, and where the installed system gets its updates from.
{
    echo
    echo "bootc --source-imgref=containers-storage:${PAYLOAD} --target-imgref=${PAYLOAD}"
    # https://bugzilla.redhat.com/show_bug.cgi?id=2332319
    echo 'bootloader --append "rootflags=compress=zstd:1"'
    echo '%include /usr/share/anaconda/post-scripts/lox.ks'
} >>/usr/share/anaconda/interactive-defaults.ks

### Lox logo and colours in the installer (again: the packages above overwrote them)
cp -a /src/system_files/usr/share/cockpit/. /usr/share/cockpit/
for size in 48x48 scalable symbolic; do
    d=/usr/share/icons/hicolor/${size}/apps
    n=org.fedoraproject.AnacondaInstaller
    [[ $size == symbolic ]] && n+=-symbolic
    mkdir -p "$d"
    rm -f "${d:?}/${n:?}".*
    cp /usr/share/pixmaps/lox-logo.svg "$d/$n.svg"
done

# Not the Lox logo for the install button: it would look like a second Start button.
sed -i 's/^Icon=.*/Icon=system-software-install/' /usr/share/applications/liveinst.desktop

### Things that make no sense on a live system
for s in rpm-ostree-countme.service tailscaled.service bazzite-hardware-setup.service ublue-hardware-setup.service \
    bootloader-update.service brew-upgrade.timer brew-update.timer brew-setup.service rpm-ostreed-automatic.timer \
    uupd.timer ublue-guest-user.service ublue-os-media-automount.service ublue-system-setup.service \
    bazzite-flatpak-manager.service ublue-flatpak-manager.service flatpak-add-fedora-repos.service \
    greenboot-set-rollback-trigger.service greenboot-healthcheck.service input-remapper.service \
    switcheroo-control.service check-sb-key.service lox-mouse.service; do
    systemctl disable "$s" 2>/dev/null || true
done
for s in podman-auto-update.timer bazzite-user-setup.service ublue-user-setup.service; do
    systemctl --global disable "$s" 2>/dev/null || true
done
dnf -y remove steam lutris bazaar waydroid || true
rm -f /etc/profile.d/verify_motd.sh /usr/share/applications/bbrew.desktop \
    /usr/share/applications/lox-updater.desktop /usr/bin/rpm-ostree

# Taskbar of the live desktop: browser, installer, files (then the Lox wallpaper/logo again).
layout=/usr/share/plasma/layout-templates/org.kde.plasma.desktop.defaultPanel/contents/layout.js
sed -i '/const allPanels/,$d' "$layout"
cat /usr/share/lox/live-pins.js \
    /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/lox-branding.js >>"$layout"
cp /usr/share/lox/live-pins.js /usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/bazzite-pins.js

### Boot files titanoboa expects
dnf -y install grub2-efi-x64-cdboot
mkdir -p /boot/efi /usr/lib/bootc-image-builder
cp -a /usr/lib/efi/*/*/EFI /boot/efi/
cp /boot/efi/EFI/fedora/grubx64.efi /boot/efi/EFI/BOOT/fbx64.efi
cp /src/iso.yaml /usr/lib/bootc-image-builder/iso.yaml

rm -f /etc/localtime
systemd-firstboot --timezone UTC

# The live root is a small RAM overlay, but installing needs a big /var/tmp.
mkdir -p /var/tmp
find /var/tmp -mindepth 1 -delete
cat >/etc/systemd/system/var-tmp.mount <<'UNIT'
[Unit]
Description=Larger tmpfs for /var/tmp on the live system

[Mount]
What=tmpfs
Where=/var/tmp
Type=tmpfs
Options=size=50%%,nr_inodes=1m

[Install]
WantedBy=local-fs.target
UNIT
# Read-only, so the copy that gets installed stays untouched.
cat >/etc/systemd/system/var-lib-flatpak.mount <<'UNIT'
[Mount]
Type=none
What=/var/lib/flatpak
Where=/var/lib/flatpak
Options=bind,ro

[Install]
WantedBy=multi-user.target
UNIT
systemctl enable var-tmp.mount var-lib-flatpak.mount

# systemd-tmpfiles can't label the install target when /mnt is a symlink
if [[ -L /mnt ]]; then
    unlink /mnt
    mkdir /mnt
fi
dnf clean all
