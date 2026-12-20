#!/bin/bash
# Steam Deck edition (lox-deck, built on bazzite-deck): the Plasma desktop only, no Game Mode.
# Everything else from Bazzite's Deck image stays: Valve's drivers and firmware updaters, fan
# control, steamos-manager (used by Lox Performance), and Steam starting quietly at login,
# which is what makes the Deck's trackpads and buttons work as a mouse and keyboard.

set -ouex pipefail

### Log in to the desktop, never Game Mode (bazzite-autologin checks this file)
mkdir -p /etc/bazzite
touch /etc/bazzite/desktop_autologin

### Game Mode isn't offered at the login screen
rm -f /usr/share/wayland-sessions/gamescope-session*.desktop

### No "Return to Gaming Mode" icon on the desktop (Bazzite's first-login setup copies it from skel)
rm -f /etc/skel/Desktop/Return.desktop
SETUP=/usr/libexec/bazzite-user-setup
if grep -q 'cp "/etc/skel/Desktop/Return.desktop"' "$SETUP"; then
    sed -i 's|^\(\s*\)cp "/etc/skel/Desktop/Return.desktop".*|\1true # Lox: no Game Mode|' "$SETUP"
else
    echo "::warning::bazzite-user-setup changed; check that it no longer adds the Return to Gaming Mode icon"
fi

### Windows mouse acceleration is for real mice; on the Deck, Steam handles the trackpads
systemctl disable lox-mouse.service
