#!/usr/bin/env bash
# Nova OS Setup's installer, run as root: nova-os-install <partition>
# stdin: line 1 the owner's password, line 2 the chosen app ids, comma-separated (may be empty),
#        line 3 the user name, line 4 the owner's full name, line 5 the computer name.
# Prints "STEP n/6 text" lines for the Setup window.
#
# Safety: it formats only the one partition it is given, and only when that partition is ext4,
# empty, or labelled NovaOS. It refuses NTFS (Windows), FAT (the EFI partition) and BitLocker.
set -euo pipefail
: "${NOVA_SYSTEM?}" "${NOVA_FLAKE:?}" "${NOVA_MAKE_ACCOUNT:?}"
part="${1:?usage: nova-os-install <partition or disk> [--replace-windows]}"
# --replace-windows: the owner chose to erase a Windows (NTFS) partition for Nova OS.
replace_windows=; [ "${2:-}" = --replace-windows ] && replace_windows=1
IFS= read -r password || true
IFS= read -r apps || true
IFS= read -r user || true
IFS= read -r fullname || true
IFS= read -r host || true
[ -n "$password" ] || { echo "ERROR no password given"; exit 2; }
case "$apps" in *[!a-z0-9,-]*) echo "ERROR bad app list"; exit 2 ;; esac
[[ "$user" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || { echo "ERROR bad user name"; exit 2; }
case " root nixos nobody lightdm messagebus sshd daemon bin users wheel nixbld " in
  *" $user "*) echo "ERROR the user name $user is taken by the system"; exit 2 ;;
esac
[[ "$host" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$ ]] || { echo "ERROR bad computer name"; exit 2; }
case "$fullname" in ""|*[:,]*) echo "ERROR bad name"; exit 2 ;; esac

step() { echo "STEP $1/6 $2"; }
fail() { echo "ERROR $*"; exit 1; }

[ -b "$part" ] || fail "$part is not a disk or partition"
whole=
if [ "$(lsblk -dno TYPE "$part")" = disk ]; then
  # A whole disk: everything on it is erased, then it gets an EFI partition and Nova OS.
  # Never the disk Setup itself runs from.
  whole=$part
  lsblk -nro FSTYPE,LABEL "$whole" | grep -qiE 'iso9660|NOVA_STICK' && fail "$whole is the Nova OS stick"
  lsblk -nro MOUNTPOINTS "$whole" | grep -q . && fail "$whole is in use"
  [ "$(lsblk -dnbo SIZE "$whole")" -ge 30000000000 ] || fail "$whole is smaller than 30 GB"
fi
fstype=$(lsblk -no FSTYPE "$part" | head -1)
label=$(lsblk -no LABEL "$part" | head -1)
[ -n "$whole" ] && fstype=
case "$fstype" in
  ""|ext4) ;;
  ntfs) [ -n "$replace_windows" ] || [ "$label" = NovaOS ] ||
          fail "$part holds $fstype, which may be Windows or the boot partition. Setup will not erase it." ;;
  *) [ "$label" = NovaOS ] || fail "$part holds $fstype, which may be Windows or the boot partition. Setup will not erase it." ;;
esac
if [ -n "$whole" ]; then
  [ -d /sys/firmware/efi ] || fail "this computer did not start the USB stick in UEFI mode"
  step 1 "Erasing the whole disk"
  for p in $(lsblk -lnpo NAME "$whole" | tail -n +2); do umount "$p" 2>/dev/null || true; done
  wipefs -a -f "$whole" >/dev/null
  # GPT: a 1 GiB EFI partition, then Nova OS on the rest.
  printf 'label: gpt\n,1GiB,U\n,,L\n' | sfdisk -q -w always "$whole"
  udevadm settle
  mapfile -t parts < <(lsblk -lnpo NAME,TYPE "$whole" | awk '$2=="part" {print $1}')
  [ "${#parts[@]}" = 2 ] || fail "making the partitions on $whole failed"
  mkfs.fat -F 32 -n NOVABOOT "${parts[0]}" >/dev/null
  part=${parts[1]}
  disk=$whole
else
disk="/dev/$(lsblk -no PKNAME "$part" | head -1)"
fi
esp=$(lsblk -lnpo NAME,PARTTYPE "$disk" | awk 'tolower($2)=="c12a7328-f81f-11d2-ba4b-00a0c93ec93b" {print $1; exit}')
[ -n "$esp" ] || fail "no EFI system partition on $disk"
[ "$esp" != "$part" ] || fail "$part is the EFI system partition"
[ -d /sys/firmware/efi ] || fail "this computer did not start the USB stick in UEFI mode"

[ -n "$whole" ] || step 1 "Erasing the partition"
umount -R /mnt 2>/dev/null || true
umount "$part" 2>/dev/null || true
wipefs -a "$part" >/dev/null
# btrfs: files are stored zstd-compressed, about a third less space for the system and apps.
mkfs.btrfs -f -q -L NovaOS "$part" >/dev/null
udevadm settle

step 2 "Preparing the disk"
mkdir -p /mnt  # NixOS does not create /mnt
mount "$part" /mnt
# Compression as a property of the top folder: every new file inherits it, so the installed
# system needs no mount option and the same system also starts from an older ext4 install.
btrfs property set /mnt compression zstd
mkdir -p /mnt/boot/efi
mount "$esp" /mnt/boot/efi
free_kb=$(df -k --output=avail /mnt/boot/efi | tail -1)
[ "$free_kb" -gt 20000 ] || fail "the EFI partition has less than 20 MB free"

step 3 "Saving your settings and app choices"
# The system's own settings, for updates; apps.json lists the ticked apps, built in with Nova OS.
mkdir -p /mnt/etc/nova-os
cp -r --no-preserve=mode "$NOVA_FLAKE"/. /mnt/etc/nova-os/
# This computer's own EFI partition (each computer's differs). Kept out of the system itself
# (modules/esp.nix finds it through a udev rule), so the Nova OS built onto this stick is exactly
# the one every computer runs.
rm -f /mnt/etc/nova-os/machine.nix
mkdir -p /mnt/var/lib/nova-os
lsblk -no UUID "$esp" | head -1 > /mnt/var/lib/nova-os/esp-uuid
[ -s /mnt/var/lib/nova-os/esp-uuid ] || fail "the EFI partition $esp has no UUID"
# The update and report keys (secrets/) are for root only on disk.
[ -d /mnt/etc/nova-os/secrets ] && chmod -R go-rwx /mnt/etc/nova-os/secrets
printf '%s' "$apps" | awk -v RS=, 'BEGIN{printf "["} NF{printf "%s\"%s\"", n++ ? "," : "", $1} END{print "]"}' \
  > /mnt/etc/nova-os/apps.json

# fsync-metadata off: no disk flush after each of thousands of packages; step 6 syncs once.
if [ -n "$NOVA_SYSTEM" ] && [ -e "$NOVA_SYSTEM" ]; then
  step 4 "Copying Nova OS. This takes a few minutes"
  # Built onto the stick (and in the setup test's store): no internet lookups, as offline each one
  # waits for a DNS timeout, and nothing to compile. Other apps download after the first sign-in.
  if ! nixos-install --system "$NOVA_SYSTEM" --no-root-passwd --no-channel-copy --substituters "" \
      --option fsync-metadata false 2>&1 | sed -u 's/^/LOG /'; then
    fail "copying Nova OS failed"
  fi
else
  step 4 "Downloading Nova OS. This takes 15 to 40 minutes, depending on the internet"
  getent hosts cache.nixos.org >/dev/null 2>&1 || getent hosts github.com >/dev/null 2>&1 ||
    fail "no internet. Connect to Wi-Fi with the network icon in the top bar, then press Install again"
  # Built from the copy on the disk, so the ticked apps are in from the first start.
  if ! nixos-install --flake "path:/mnt/etc/nova-os#nova" --no-root-passwd --no-channel-copy \
      --option fsync-metadata false 2>&1 | sed -u 's/^/LOG /'; then
    fail "downloading Nova OS failed. Check the internet and press Install again"
  fi
  # The apps are already in: nothing to download on the first start.
  mkdir -p /mnt/var/lib/nova-os && touch /mnt/var/lib/nova-os/apps-done
fi

step 5 "Making your account"
# The account is made here, not in Nova OS's settings, so each owner picks their own name
# (users.mutableUsers keeps it through updates). The same script the laptop test runs.
mkdir -p /mnt/root
install -m 700 "$NOVA_MAKE_ACCOUNT" /mnt/root/.nova-make-account
printf '%s\n%s\n%s\n%s\n' "$user" "$fullname" "$password" "$host" > /mnt/root/.nova-account
chmod 600 /mnt/root/.nova-account
nixos-enter --root /mnt -c 'bash /root/.nova-make-account < /root/.nova-account' >/dev/null 2>&1 \
  || { rm -f /mnt/root/.nova-account /mnt/root/.nova-make-account; fail "making your account failed"; }
rm -f /mnt/root/.nova-account /mnt/root/.nova-make-account

step 6 "Finishing"
# The Wi-Fi network Setup connected to, so Nova OS is online from its first start (app downloads,
# updates) without the owner having to find the network menu. Profiles tied to the stick's own
# live user (permissions=user:nixos) are opened to every user.
if [ -d /etc/NetworkManager/system-connections ]; then
  install -d -m 700 /mnt/etc/NetworkManager/system-connections
  find /etc/NetworkManager/system-connections -maxdepth 1 -type f -name '*.nmconnection' \
    -exec cp -t /mnt/etc/NetworkManager/system-connections/ {} + 2>/dev/null || true
  find /mnt/etc/NetworkManager/system-connections -type f \
    -exec sed -i '/^permissions=/d' {} + -exec chmod 600 {} + 2>/dev/null || true
fi
sync
umount -R /mnt
echo "DONE"
