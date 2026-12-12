{ lib, pkgs, modulesPath, novaos-system, ... }:
# The Nova stick, the Nova OS Setup USB stick: a live Nova OS desktop (MATE, Linda speaking with Alan) that opens
# Nova OS Setup, which copies the ready-built Nova OS from the stick. Other apps download later.
{
  imports = [
    "${modulesPath}/installer/cd-dvd/installation-cd-base.nix"
    ../modules/desktop-mate.nix
    ../modules/audio.nix
    ../modules/wifi.nix
    ../modules/stick-log.nix
    ../modules/linda.nix
    ../modules/piper.nix
    ../modules/speech.nix
    ../modules/look.nix
    ../modules/setup.nix
    # The same shortcuts as Nova OS: Win+T or Win+B to the panels, Ctrl+Alt+T for the terminal.
    ../modules/keybindings.nix
    # Nova Search: the Windows key tapped alone opens it (the stick showed an error without it).
    ../modules/nova-search.nix
  ];

  networking.hostName = "nova-setup";

  # The stick carries Nova OS ready-built, the exact system the tests check: Setup copies it with
  # no internet, and the computer compiles nothing. Building it on the computer during Setup
  # downloaded compilers (two Rust toolchains, LLVM, MinGW) and built about 750 packages there;
  # any one of them failing, or the Wi-Fi dropping, stopped the install.
  nova.setupSystem = novaos-system;
  # machine.nix belongs to one computer (an install from before the EFI partition moved to
  # /var/lib/nova-os/esp-uuid). Built into the stick it would point every computer at that one's
  # EFI partition.
  assertions = [ {
    assertion = !(builtins.pathExists ../machine.nix);
    message = "nixos/machine.nix is one computer's own settings: build the stick from a clean checkout.";
  } ];
  # No MBROLA voices on the stick (650 MB unpacked); Setup speaks with Alan and espeak-ng.
  # Laptops keep nixpkgs' espeak-ng, so they download it ready-made and compile nothing.
  nixpkgs.overlays = [ (final: prev: { espeak-ng = prev.espeak-ng.override { mbrolaSupport = false; }; }) ];
  isoImage.volumeID = lib.mkForce "NOVA_STICK";
  image.baseName = lib.mkForce "nova-stick";
  # xz with the x86 code filter: the smallest image. Packing time is set by mksquashfs reading
  # the store's files one by one (measured: compression threads idle, disk nearly idle), so the
  # strongest compression costs little extra time. Setup unpacks it a little slower than zstd.
  # -no-progress: mksquashfs redraws a progress bar many times a second, and inside nix build
  # (with -L) every redraw goes through Nix's log; packing then sat waiting (main thread blocked,
  # cores and disk idle, nix itself at 1.4 GB). The same pack outside Nix, without the bar,
  # used 7 cores. These words go straight onto mksquashfs's command line after -comp.
  isoImage.squashfsCompression = "xz -Xdict-size 100% -Xbcj x86 -no-progress";

  # A small stick: no manuals, English UK only, and only what Setup needs from MATE.
  documentation.enable = lib.mkForce false;
  documentation.nixos.enable = lib.mkForce false;
  documentation.man.enable = lib.mkForce false;
  documentation.info.enable = lib.mkForce false;
  documentation.doc.enable = lib.mkForce false;
  i18n.defaultLocale = "en_GB.UTF-8";
  i18n.supportedLocales = [ "C.UTF-8/UTF-8" "en_GB.UTF-8/UTF-8" ];
  environment.mate.excludePackages = with pkgs; [
    eom mate-calc mate-system-monitor mozo mate-backgrounds mate-screensaver mate-applets mate-user-guide yelp
  ];

  # Same kernel and drivers as the installed laptop, so the disk (behind Intel VMD) and Wi-Fi work.
  boot.kernelPackages = pkgs.linuxPackages_latest;
  # The installer image adds ZFS, which does not build for the newest kernel. Nova OS uses ext4.
  boot.supportedFilesystems.zfs = lib.mkForce false;
  boot.initrd.availableKernelModules = [ "vmd" "nvme" ];
  hardware.enableRedistributableFirmware = true;

  # The live user "nixos" (from installation-cd-base) logs in by itself and may use sudo without a password.
  services.displayManager.autoLogin.user = "nixos";
  networking.networkmanager.enable = true;
  # sudo writes every command line to the log. Setup connects to Wi-Fi with "sudo nmcli ... password
  # <the password>", so the Wi-Fi password ended up in the log saved to D:. The live user's sudo is not logged.
  security.sudo.extraConfig = "Defaults:nixos !syslog\n";
  # No networking.wireless.enable = false here: NixOS's NetworkManager runs wpa_supplicant through
  # networking.wireless (D-Bus controlled). Forcing it off left the stick's Wi-Fi card "unavailable"
  # in NetworkManager, with no networks, while the card itself worked (wlp1s0, not blocked).
  services.xserver.xkb.layout = "gb";
}
