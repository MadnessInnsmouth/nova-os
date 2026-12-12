{ ... }:
# modules/esp.nix: /boot/efi is the EFI partition named in /var/lib/nova-os/esp-uuid (or labelled
# NOVABOOT without it), found by a udev rule, so the same system works on every computer. A
# computer whose EFI partition is not found still starts normally (nofail).
{
  name = "esp";

  nodes.machine = { pkgs, ... }: {
    imports = [ ../modules/esp.nix ];
    # A test VM mounts only virtualisation.fileSystems; this is the entry esp.nix makes.
    virtualisation.fileSystems."/boot/efi" = {
      device = "/dev/disk/nova-esp";
      fsType = "vfat";
      options = [ "umask=0077" "nofail" "x-systemd.automount" "x-systemd.device-timeout=15s" ];
    };
    virtualisation.emptyDiskImages = [ 256 256 ];
    environment.systemPackages = with pkgs; [ parted dosfstools grub2_efi ];
  };

  testScript = ''
    def esp_is(dev):
        machine.succeed("udevadm trigger --settle --subsystem-match=block")
        got = machine.succeed("readlink -f /dev/disk/nova-esp").strip()
        assert got == dev, f"/dev/disk/nova-esp is {got}, expected {dev}"

    # No EFI partition anywhere: Nova OS still starts all the way, /boot/efi just stays empty.
    machine.wait_for_unit("multi-user.target")
    state = machine.succeed("systemctl is-system-running --wait || true").strip()
    assert state in ("running", "degraded"), state
    machine.fail("findmnt -t vfat /boot/efi")
    machine.fail("test -e /dev/disk/nova-esp")

    # Two EFI partitions, as with Windows on one disk and a second disk.
    for disk, label in (("/dev/vdb", "SYSTEM"), ("/dev/vdc", "OTHER")):
        machine.succeed(
            f"parted -s {disk} mklabel gpt mkpart ESP fat32 1MiB 100% set 1 esp on",
            "udevadm settle",
            f"mkfs.vfat -n {label} {disk}1",
        )
    uuid_b = machine.succeed("blkid -s UUID -o value /dev/vdb1").strip()
    uuid_c = machine.succeed("blkid -s UUID -o value /dev/vdc1").strip()

    # Without the file and without a NOVABOOT label, neither one is taken.
    machine.succeed("udevadm trigger --settle --subsystem-match=block")
    machine.fail("test -e /dev/disk/nova-esp")

    # The file names one: that one, and it mounts at /boot/efi.
    machine.succeed(f"mkdir -p /var/lib/nova-os && echo {uuid_b} > /var/lib/nova-os/esp-uuid")
    esp_is("/dev/vdb1")
    machine.succeed("systemctl start boot-efi.mount", "findmnt -t vfat -no SOURCE /boot/efi | grep -qx /dev/vdb1", "systemctl stop boot-efi.mount")

    # Upper or lower case, with spaces around it: the same partition.
    machine.succeed(f"echo ' {uuid_c.upper()} ' > /var/lib/nova-os/esp-uuid")
    esp_is("/dev/vdc1")

    # No file: the partition labelled NOVABOOT (a whole-disk install from before the file).
    machine.succeed("rm /var/lib/nova-os/esp-uuid", "fatlabel /dev/vdc1 NOVABOOT")
    esp_is("/dev/vdc1")

    # After a restart the named partition is mounted by itself.
    machine.succeed(f"echo {uuid_b} > /var/lib/nova-os/esp-uuid", "sync")
    machine.shutdown()
    machine.start()
    machine.wait_for_unit("multi-user.target")
    # The boot menu install of an update, as the first thing to touch /boot/efi: GRUB lands on the
    # EFI partition, not in an empty folder on the root.
    machine.succeed("systemctl stop boot-efi.mount || true")
    machine.succeed("grub-install --target=x86_64-efi --efi-directory=/boot/efi --boot-directory=/tmp/grubboot"
                    " --no-nvram --removable")
    machine.succeed("findmnt -t vfat -no SOURCE /boot/efi | grep -qx /dev/vdb1",
                    "test -e /boot/efi/EFI/BOOT/BOOTX64.EFI")
    # It is mounted the first time it is used, however late the disk appeared.
    machine.wait_until_succeeds("ls /boot/efi >/dev/null && findmnt -t vfat -no SOURCE /boot/efi | grep -qx /dev/vdb1", timeout=120)
  '';
}
