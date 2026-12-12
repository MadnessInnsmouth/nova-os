{ inputs, novaos-system, novaos-flake }:
# Nova OS Setup's installer on a disk laid out like the laptop's: EFI partition, a Windows (NTFS)
# partition and the old Nova OS partition. Setup must refuse Windows and install Nova OS there.
{
  name = "setup";

  node.specialArgs = { inherit inputs novaos-system novaos-flake; };

  nodes.machine = { pkgs, lib, ... }: {
    imports = [
      ../modules/setup.nix
      # The test VM is not an ISO; this stands in for the ISO option setup.nix sets.
      { options.isoImage.storeContents = lib.mkOption { type = lib.types.listOf lib.types.package; default = [ ]; }; }
    ];
    virtualisation.useEFIBoot = true;
    virtualisation.memorySize = 6144;
    virtualisation.cores = 4;  # the install copies thousands of packages; one core made it crawl
    virtualisation.diskSize = 4096;
    # MiB, sparse. Setup offers only partitions and disks of 30 GB or more. The second disk is new
    # and empty: Setup erases it whole.
    virtualisation.emptyDiskImages = [ 36864 36864 ];
    # The laptop system must be in this VM's Nix store for nixos-install to copy it.
    virtualisation.additionalPaths = [ novaos-system ];
    nova.setupSystem = novaos-system;
    environment.systemPackages = with pkgs; [ parted dosfstools ntfs3g ];
  };

  testScript = ''
    machine.wait_for_unit("multi-user.target")
    disk = "/dev/vdb"
    machine.succeed(
        f"parted -s {disk} mklabel gpt"
        f" mkpart ESP fat32 1MiB 257MiB set 1 esp on"
        f" mkpart Windows ntfs 257MiB 1281MiB"
        f" mkpart NovaOS ext4 1281MiB 100%",
        "udevadm settle",
        f"mkfs.vfat -n SYSTEM {disk}1",
        f"mkfs.ntfs -f -L OS {disk}2",
        f"mkfs.ext4 -q -L NovaOS {disk}3",
    )

    # Setup refuses the Windows partition and the EFI partition.
    out = machine.fail(f"printf 'secret-pw\\n\\nsam\\nSam Test\\nsamsbook\\n' | nova-os-install {disk}2")
    assert "will not erase" in out, out
    machine.fail(f"printf 'secret-pw\\n\\nsam\\nSam Test\\nsamsbook\\n' | nova-os-install {disk}1")
    # A user name that would be read as a command is refused.
    machine.fail(f"printf 'secret-pw\\n\\nsam;reboot\\nSam\\nsamsbook\\n' | nova-os-install {disk}3")

    # The setup app offers only the Nova OS partition.
    listing = machine.succeed("NOVA_SETUP_TEST=list nova-os-setup")
    print(listing)
    assert "NovaOS" in listing and f"{disk}3" in listing and f"{disk}2" not in listing, listing
    # The partition comes first; whole disks after it, with the warning; never the system's own disk.
    lines = listing.strip().splitlines()
    assert f"{disk}3" in lines[0], lines
    assert any("Erase the whole disk" in l and "/dev/vdc" in l and "Windows included" in l for l in lines), lines
    assert not any("/dev/vda" in l for l in lines), lines

    # Install onto the Nova OS partition.
    # Setup offers no apps: they are chosen at the first sign-in.
    assert machine.succeed("NOVA_SETUP_TEST=apps nova-os-setup").strip() == ""
    # In the background, so a stall shows: every minute the log's end and the newest processes.
    machine.succeed(
        f"(printf 'secret-pw\\n\\nsam\\nSam Test\\nsamsbook\\n' | nova-os-install {disk}3 > /tmp/install.log 2>&1;"
        " echo $? > /tmp/install.rc) > /dev/null 2>&1 &"
    )
    for minute in range(90):
        if machine.execute("test -e /tmp/install.rc")[0] == 0:
            break
        machine.sleep(60)
        print(f"--- install, minute {minute + 1}")
        print(machine.execute("tail -n 4 /tmp/install.log; free -m | head -2;"
                              " ps -eo etime,pcpu,args --sort=start_time | tail -n 8 | cut -c1-200")[1])
    out = machine.succeed("cat /tmp/install.log")
    print(out[-3000:])
    assert machine.succeed("cat /tmp/install.rc").strip() == "0", out
    assert "DONE" in out, out

    # The result: a NixOS root with the chosen account, name and computer name, GRUB on the EFI
    # partition, automatic sign-in for that account, settings saved.
    machine.succeed(f"mount {disk}3 /mnt", f"mount {disk}1 /mnt/boot/efi")
    machine.succeed("test -e /mnt/etc/NIXOS || test -L /mnt/nix/var/nix/profiles/system")
    machine.succeed("test -s /mnt/boot/grub/grub.cfg")
    print(machine.succeed("find /mnt/boot/efi/EFI -maxdepth 2"))
    machine.succeed("ls /mnt/boot/efi/EFI/*/grubx64.efi")
    machine.succeed("grep -q '^sam:\\$' /mnt/etc/shadow")
    machine.succeed("grep -q '^sam:x:1000:100:Sam Test:/home/sam:' /mnt/etc/passwd")
    machine.succeed("grep -q '^wheel:.*sam' /mnt/etc/group")
    machine.succeed("test -d /mnt/home/sam && test \"$(stat -c %u /mnt/home/sam)\" = 1000")
    machine.succeed("grep -qx samsbook /mnt/etc/hostname")
    machine.succeed("grep -qx autologin-user=sam /mnt/etc/lightdm/lightdm.conf.d/50-nova-autologin.conf")
    machine.fail("test -e /mnt/root/.nova-account")
    machine.succeed("test -e /mnt/etc/nova-os/flake.nix")
    assert machine.succeed("cat /mnt/etc/nova-os/apps.json").strip() == '[]'
    machine.succeed(f"blkid -s LABEL -o value {disk}3 | grep -qx NovaOS",
                    f"blkid -s TYPE -o value {disk}3 | grep -qx btrfs",
                    "btrfs property get /mnt compression | grep -q zstd")
    # Only Nova OS is installed; other apps are chosen at the first sign-in.
    machine.fail("ls /mnt/nix/store | grep -q google-chrome")
    # Windows' partition is untouched.
    machine.succeed(f"blkid -s LABEL -o value {disk}2 | grep -qx OS")
    # This computer's own EFI partition is named in /var/lib/nova-os/esp-uuid, outside the system,
    # so the system copied from the stick stays the same on every computer.
    esp_uuid = machine.succeed(f"blkid -s UUID -o value {disk}1").strip()
    machine.succeed(f"grep -qix '{esp_uuid}' /mnt/var/lib/nova-os/esp-uuid")
    machine.fail("test -e /mnt/etc/nova-os/machine.nix")
    machine.succeed("umount -R /mnt")

    # A new, empty disk: Setup erases it whole, makes an EFI partition and installs Nova OS.
    whole = "/dev/vdc"
    machine.succeed(
        f"(printf 'secret-pw\\n\\nkim\\nKim Test\\nkimsbook\\n' | nova-os-install {whole} > /tmp/whole.log 2>&1;"
        " echo $? > /tmp/whole.rc) > /dev/null 2>&1 &"
    )
    machine.wait_until_succeeds("test -e /tmp/whole.rc", timeout=5400)
    out = machine.succeed("cat /tmp/whole.log")
    print(out[-2000:])
    assert machine.succeed("cat /tmp/whole.rc").strip() == "0", out
    machine.succeed(f"blkid -s LABEL -o value {whole}1 | grep -qx NOVABOOT",
                    f"blkid -s LABEL -o value {whole}2 | grep -qx NovaOS",
                    f"lsblk -no PARTTYPE {whole}1 | grep -qi c12a7328-f81f-11d2-ba4b-00a0c93ec93b")
    machine.succeed(f"mount {whole}2 /mnt", f"mount {whole}1 /mnt/boot/efi")
    machine.succeed("ls /mnt/boot/efi/EFI/*/grubx64.efi", "test -s /mnt/boot/grub/grub.cfg")
    machine.succeed("grep -q '^kim:x:1000:100:Kim Test:/home/kim:' /mnt/etc/passwd")
    whole_uuid = machine.succeed(f"blkid -s UUID -o value {whole}1").strip()
    machine.succeed(f"grep -qix '{whole_uuid}' /mnt/var/lib/nova-os/esp-uuid")
    machine.succeed("umount -R /mnt")
    # The first disk is untouched by the second install.
    machine.succeed(f"blkid -s LABEL -o value {disk}2 | grep -qx OS")
  '';
}
