{ lib, pkgs, ... }:
# The owner's laptop: ASUS Vivobook S 16 (S3607CA), Intel Core Ultra 7 255H (Arrow Lake),
# Realtek RTL8852BE Wi-Fi, 1 TB NVMe shared with Windows 11.
#
# Disk (nvme0n1, GPT, UEFI):
#   p1  260 MB  EFI system partition, shared with Windows (147 MB free)
#   p3  150 GiB Windows (NTFS), shrunk on 2026-12-10
#   p7  61 GB   Shared (NTFS), for Windows and Nova OS
#   p6  800 GB  Nova OS (btrfs with zstd, label NovaOS), this system. Nova OS Setup formats it.
{
  imports = (if builtins.pathExists ../machine.nix then [ ../machine.nix ] else [ ]) ++ [
    ../modules/desktop-mate.nix
    ../modules/audio.nix
    ../modules/wifi.nix
    ../modules/esp.nix
    ../modules/linda.nix
    ../modules/piper.nix
    ../modules/speech.nix
    ../modules/novaos-scripts.nix
    ../modules/nova-tools.nix
    ../modules/keybindings.nix
    ../modules/nova-search.nix
    ../modules/apps.nix
    ../modules/first-boot-apps.nix
    ../modules/look.nix
    ../modules/airplay.nix
    ../modules/nova-update.nix
  ];

  # Disk space: identical files in the store share one copy, and versions older than 14 days
  # (after updates) are removed each week. The boot menu keeps the last 5 versions.
  nix.settings.auto-optimise-store = true;
  nix.gc = { automatic = true; dates = "weekly"; options = "--delete-older-than 14d"; persistent = true; };

  # The computer name is the owner's: Setup writes /etc/hostname, Settings changes it (hostnamectl).
  networking.hostName = "";
  time.timeZone = "Europe/London";
  i18n.defaultLocale = "en_GB.UTF-8";
  i18n.supportedLocales = [ "C.UTF-8/UTF-8" "en_GB.UTF-8/UTF-8" ];
  # Man pages stay; the NixOS manual (rebuilt on every update), info pages and /share/doc go.
  documentation.nixos.enable = false;
  documentation.info.enable = false;
  documentation.doc.enable = false;
  console.keyMap = "uk";
  services.xserver.xkb.layout = "gb";

  # --- Hardware ----------------------------------------------------------------------------
  # Disk drivers the root disk may need, on any computer: NVMe (vmd when it sits behind Intel
  # VMD, as on the owner's laptop), SATA (ahci, older laptops and desktops), eMMC and SD (cheap
  # laptops), USB. Only the ones that match the computer's hardware load.
  boot.initrd.availableKernelModules = [ "vmd" "nvme" "ahci" "ata_piix" "sd_mod" "sr_mod"
    "xhci_pci" "ehci_pci" "thunderbolt" "usb_storage" "uas" "usbhid"
    "mmc_block" "sdhci_pci" "rtsx_pci_sdmmc" "virtio_pci" "virtio_blk" ];
  # The root partition is ext4 (Setup before 2026-12-11) or btrfs with zstd compression (Setup
  # since). fsType "auto" reads which from the partition, so one system fits both.
  boot.initrd.supportedFilesystems = [ "ext4" "btrfs" ];
  boot.kernelModules = [ "kvm-intel" "kvm-amd" ];
  # Arrow Lake graphics and the RTL8852BE need a recent kernel; Ubuntu ran 7.0.
  boot.kernelPackages = pkgs.linuxPackages_latest;
  # Kernel options Ubuntu used on this laptop: OLED backlight through DPCD, and NVMe settings
  # that stopped the disk from dropping out after power saving.
  # The disk sits behind Intel VMD, which loses some "done" signals (the kernel log: "I/O timeout,
  # completion polled", 538 in 3 hours on Nova OS). Each one froze disk work until the timeout;
  # 2 seconds in place of 8 makes each freeze a quarter as long. VMD off in the BIOS ends them.
  boot.kernelParams = [ "i915.enable_dpcd_backlight=1" "nvme_core.default_ps_max_latency_us=0" "nvme_core.io_timeout=2" ];
  hardware.enableRedistributableFirmware = true;
  # Microcode for both makers: each CPU loads only its own.
  hardware.cpu.intel.updateMicrocode = true;
  hardware.cpu.amd.updateMicrocode = true;
  hardware.graphics.enable = true;
  # Video decoding: intel-media-driver for Intel; AMD's driver (radeonsi) comes with Mesa.
  # libva picks the one that matches the GPU, so no LIBVA_DRIVER_NAME.
  hardware.graphics.extraPackages = [ pkgs.intel-media-driver ];
  hardware.bluetooth.enable = true;
  # Bluetooth starts off and turns on from the top bar or Settings: about 1 to 2% battery.
  hardware.bluetooth.powerOnBoot = false;
  networking.networkmanager.enable = true;
  nixpkgs.hostPlatform = "x86_64-linux";

  fileSystems."/" = {
    # By label: Nova OS Setup formats the partition with this label, which gives it a new UUID.
    device = "/dev/disk/by-label/NovaOS";
    fsType = "auto";
  };
  # Shared with Windows: the NTFS partition "Shared" (about 61 GB) between Windows and Nova OS.
  # nofail: a Windows Fast Startup that leaves it locked never stops Nova OS starting.
  # Only where a partition is labelled Shared; it shows in the file manager's sidebar.
  fileSystems."/media/Shared" = {
    device = "/dev/disk/by-label/Shared";
    fsType = "ntfs3";
    options = [ "nofail" "uid=1000" "gid=100" "umask=022" "windows_names" "x-systemd.device-timeout=5s"
                "x-gvfs-show" "x-gvfs-name=Shared" ];
  };
  # The EFI partition at /boot/efi: modules/esp.nix.
  zramSwap.enable = true;
  # When memory runs out, earlyoom closes the largest app before the desktop freezes.
  # Never the screen reader or speech first: Linda (a Python program), Piper, Speech Dispatcher
  # and the desktop itself are the last to go; a browser, an Electron app or a game the first.
  # Without this the "largest app" could be Linda, leaving the owner with no way to use the computer.
  services.earlyoom = {
    enable = true; freeMemThreshold = 4; enableNotifications = true;
    extraArgs = [
      "--avoid" "^(python3.*|\\.?linda.*|piper|speech-dispatch|sd_generic|sd_espeak-ng|Xorg|mate-session|marco|mate-panel|lightdm|pipewire|wireplumber)$"
      "--prefer" "^(chrome|google-chrome|electron|steam|steamwebhelper|Discord|spotify|soffice.bin|wine.*|.*\\.exe)$"
    ];
  };

  # --- Boot --------------------------------------------------------------------------------
  # GRUB, with kernels on the ext4 root: the shared EFI partition has 147 MB free, too little for
  # systemd-boot, which copies every kernel there. GRUB puts only its own small file on it.
  # os-prober adds Windows to the menu.
  boot.loader.efi.efiSysMountPoint = "/boot/efi";
  boot.loader.efi.canTouchEfiVariables = true;
  boot.loader.grub = {
    enable = true;
    efiSupport = true;
    device = "nodev";
    useOSProber = true;
    configurationLimit = 5;
  };
  boot.loader.timeout = 5;

  # --- Owner -------------------------------------------------------------------------------
  # The owner's account is not written here: Nova OS Setup makes it with the name, user name and
  # password the owner types (uid 1000, groups wheel, networkmanager, audio, video, input), and
  # mutable users keep it through every update. Setup also writes the automatic sign-in for it
  # (/etc/lightdm/lightdm.conf.d/50-nova-autologin.conf).
  users.mutableUsers = true;
  services.displayManager.autoLogin.enable = lib.mkForce false;

  # Nix with flakes, so the owner can update with nixos-rebuild.
  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  nix.settings.trusted-users = [ "root" "@wheel" ];

  system.stateVersion = "25.11";
}
