{ lib, pkgs, ... }:
{
  # The EFI partition differs on every computer. Setup writes its UUID to /var/lib/nova-os/esp-uuid
  # and the udev rule below names that partition /dev/disk/nova-esp, so the system itself is the
  # same on every computer and the USB stick can carry it ready-built. Without the file, the
  # partition labelled NOVABOOT (a whole-disk install) is the one. Installs from before this have
  # machine.nix, whose by-uuid device still wins.
  # nofail: a missing EFI partition never stops Nova OS starting (it only matters for updates).
  # automount: mounted the first time something uses it (the boot menu install in an update), so
  # a disk that is slow to appear at start-up (the NVMe behind Intel VMD) cannot miss the mount;
  # a plain nofail mount gave up after the device timeout and never tried again (tests/esp.nix).
  fileSystems."/boot/efi" = {
    device = lib.mkDefault "/dev/disk/nova-esp";
    fsType = "vfat";
    options = [ "umask=0077" "nofail" "x-systemd.automount" "x-systemd.device-timeout=15s" ];
  };
  services.udev.extraRules = let
    match = pkgs.writeShellScript "nova-esp-match" ''
      # nova-esp-match <filesystem UUID> <label>: is this the computer's own EFI partition?
      f=/var/lib/nova-os/esp-uuid
      if [ -s "$f" ]; then
        want=$(${pkgs.coreutils}/bin/tr -d ' \n' < "$f")
        [ "''${1,,}" = "''${want,,}" ]
      else
        [ "$2" = NOVABOOT ]
      fi
    '';
  in ''
    SUBSYSTEM=="block", ENV{ID_PART_ENTRY_TYPE}=="c12a7328-f81f-11d2-ba4b-00a0c93ec93b", ENV{ID_FS_UUID}=="?*", PROGRAM="${match} $env{ID_FS_UUID} $env{ID_FS_LABEL}", SYMLINK+="disk/nova-esp"
  '';
}
