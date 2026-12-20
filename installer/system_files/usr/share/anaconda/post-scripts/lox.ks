%pre
mkdir -p /tmp/lox-install-logs
%end

# Must match efi_dir in profile.d/lox.conf: clear leftovers of an earlier install.
%pre-install --erroronfail
rm -rf /mnt/sysroot/boot/efi/EFI/fedora
%end

%post --erroronfail --log=/tmp/lox-flatpak-remote.log
systemctl disable flatpak-add-fedora-repos.service || :
%end

# Copy the apps from the live system (no download needed).
%post --erroronfail --nochroot --log=/tmp/lox-install-logs/flatpaks.log
deployment="$(ostree rev-parse --repo=/mnt/sysimage/ostree/repo ostree/1/1/0)"
target="/mnt/sysimage/ostree/deploy/default/deploy/$deployment.0/var/lib/"
mkdir -p "$target"
rsync -aAXUHKP --open-noatime /var/lib/flatpak "$target"
sync "$target"
%end

%post --erroronfail --log=/tmp/lox-selinux.log
setenforce 0 || true
restorecon -R /etc/selinux
restorecon -R /var/lib/flatpak
%end

# Lox's kernel is signed with Universal Blue's key. With Secure Boot on, that key must be
# confirmed once on the blue screen at the next start. Without Secure Boot, nothing to do.
%post --nochroot --log=/tmp/lox-install-logs/secureboot.log
KEY=/etc/pki/akmods/certs/akmods-ublue.der
if [ -f "$KEY" ] && mokutil --sb-state 2>/dev/null | grep -qi "SecureBoot enabled"; then
    mokutil --timeout -1 || :
    printf 'universalblue\nuniversalblue\n' | mokutil --import "$KEY" || :
    run0 --user=liveuser yad --title="Secure Boot" --on-top --button=OK:0 --width=520 --image=dialog-information \
        --text="<b>One more step at the next start</b>\n\nA blue screen will appear. Choose <b>Enroll MOK</b>, <b>Continue</b>, <b>Yes</b>, and type this password:\n\n<b>universalblue</b>\n\nIf you skip it, Lox won't start while Secure Boot is on." || :
fi
%end

%onerror
run0 --user=liveuser yad --title="Lox installer" --text-info --no-buttons --width=700 --height=450 \
    --text="The installation failed. Please report it at github.com/JoshyMicMac/lox/issues with this log." \
    < /tmp/anaconda.log
%end
