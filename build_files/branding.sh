#!/bin/bash
# Lox branding: replace the user-visible "Bazzite" name, logo and links.
#
# The files (logo, About page, welcome banner, fastfetch logo, boot-splash
# watermark) come from system_files/. This script rewrites the generated
# metadata and rebuilds the initramfs so the boot splash shows Lox too.
#
# ID=bazzite stays as it is on purpose: Bazzite's own scripts check it, and
# what people see comes from NAME/PRETTY_NAME/BOOTLOADER_NAME.

set -ouex pipefail

IMAGE_NAME="${IMAGE_NAME:-lox}"
IMAGE_VENDOR="${IMAGE_VENDOR:-joshymicmac}"
REPO_URL="https://github.com/JoshyMicMac/lox"

### os-release (System Settings, boot menu, fastfetch, hostnamectl)
sed -i -E \
    -e 's/^NAME=.*/NAME="Lox"/' \
    -e 's/^PRETTY_NAME=.*/PRETTY_NAME="Lox"/' \
    -e 's/^LOGO=.*/LOGO=lox-logo/' \
    -e 's/^DEFAULT_HOSTNAME=.*/DEFAULT_HOSTNAME="lox"/' \
    -e "s|^HOME_URL=.*|HOME_URL=\"${REPO_URL}\"|" \
    -e "s|^DOCUMENTATION_URL=.*|DOCUMENTATION_URL=\"${REPO_URL}#readme\"|" \
    -e "s|^SUPPORT_URL=.*|SUPPORT_URL=\"${REPO_URL}/issues\"|" \
    -e "s|^BUG_REPORT_URL=.*|BUG_REPORT_URL=\"${REPO_URL}/issues\"|" \
    -e 's/^BOOTLOADER_NAME="Bazzite/BOOTLOADER_NAME="Lox/' \
    -e "s/^VARIANT_ID=.*/VARIANT_ID=${IMAGE_NAME}/" \
    -e "s/^IMAGE_ID=\"?bazzite[^-]*-/IMAGE_ID=\"${IMAGE_NAME}-/" \
    /usr/lib/os-release
cat /usr/lib/os-release

### /etc/system-release (GRUB's distributor name)
sed -i 's/^Bazzite/Lox/' /etc/system-release
cat /etc/system-release

### image-info.json: Bazzite's ujust helpers read the image name/vendor from here
INFO=/usr/share/ublue-os/image-info.json
if [[ -f $INFO ]]; then
    python3 - "$INFO" "$IMAGE_NAME" "$IMAGE_VENDOR" <<'EOF'
import json, sys
path, name, vendor = sys.argv[1:]
d = json.load(open(path))
d.update({"image-name": name, "image-vendor": vendor, "image-tag": "latest", "image-branch": "latest",
          "image-ref": f"ostree-unverified-registry:ghcr.io/{vendor}/{name}"})
json.dump(d, open(path, "w"), indent=2)
print(json.dumps(d, indent=2))
EOF
fi

### Logo icons: Bazzite's logo icon names now show the Lox logo (Start button, About fallbacks)
for name in distributor-logo-steamdeck distributor-logo distributor-logo-white bazzite-logo bazzite-logo-white bazzite-logo-le; do
    f=/usr/share/icons/hicolor/scalable/places/${name}.svg
    [[ -e $f ]] && cp -f /usr/share/pixmaps/lox-logo.svg "$f"
done
for f in /usr/share/pixmaps/fedora-logo-sprite.svg /usr/share/pixmaps/fedora_whitelogo.svg /usr/share/ublue-os/bazzite/logo.svg; do
    [[ -e $f ]] && cp -f /usr/share/pixmaps/lox-logo.svg "$f"
done
# Loading screen between login and desktop (its theme has its own copy of the logo)
find /usr/share/plasma/look-and-feel -name bazzite_logo.svgz -print |
    while read -r f; do gzip -nc /usr/share/pixmaps/lox-logo.svg >"$f"; done
gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true

### Wallpaper: new users get the Lox wallpaper and Start icon (existing users via the update script)
LAYOUT=/usr/share/plasma/layout-templates/org.kde.plasma.desktop.defaultPanel/contents/layout.js
UPDATE=/usr/share/plasma/shells/org.kde.plasma.desktop/contents/updates/lox-branding.js
if [[ -f $LAYOUT ]] && ! grep -q LOX_WALLPAPER "$LAYOUT"; then
    printf '\n' >>"$LAYOUT"
    cat "$UPDATE" >>"$LAYOUT"
fi
# Login screen (plasmalogin) wallpaper
LOGIN=/usr/lib/plasmalogin/defaults.conf
LOX_WP=/usr/share/wallpapers/Lox/contents/images/3840x2160.jpg
if [[ -f $LOGIN ]]; then
    sed -i -E "s#^(Image|PreviewImage)=.*#\1=file://${LOX_WP}#" "$LOGIN"
    cat "$LOGIN"
fi

### Boot splash: the Plymouth watermark lives in the initramfs, so rebuild it
# (same dracut call as Bazzite's build-initramfs.sh).
KVER=$(find /usr/lib/modules -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort -V | tail -1)
INITRAMFS="/usr/lib/modules/${KVER}/initramfs.img"
TMP_OS_RELEASE=$(mktemp)
cp /usr/lib/os-release "$TMP_OS_RELEASE"
sed -Ei -e '/^((OSTREE_)?(IMAGE_)?VERSION|PRETTY_NAME|BUILD_ID|BOOTLOADER_NAME|IMAGE_ID)=/d' /usr/lib/os-release
DRACUT_NO_XATTR=1 /usr/bin/dracut --no-hostonly --kver "$KVER" --reproducible --add fido2 -f "$INITRAMFS"
cp "$TMP_OS_RELEASE" /usr/lib/os-release
rm -f "$TMP_OS_RELEASE"
chmod 0600 "$INITRAMFS"
