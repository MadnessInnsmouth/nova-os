{ config, pkgs, lib, novaos-flake, ... }:
# Nova OS Setup and its root installer, for the USB stick (hosts/installer.nix).
let
  python = pkgs.python3.withPackages (ps: [ ps.pygobject3 ]);

  nova-os-install = pkgs.writeShellApplication {
    name = "nova-os-install";
    runtimeInputs = (with pkgs; [ util-linux e2fsprogs btrfs-progs dosfstools gawk gnused findutils coreutils systemd ])
      ++ [ pkgs.nixos-install-tools ];
    # The system and settings to install are fixed in the script, so sudo needs to pass no variables.
    # NOVA_SYSTEM: the Nova OS built onto the stick (hosts/installer.nix), copied with no internet
    # and nothing compiled on the computer. Without it Setup downloads and builds from NOVA_FLAKE.
    text = ''
      export NOVA_SYSTEM=${if config.nova.setupSystem == null then "" else config.nova.setupSystem}
      export NOVA_FLAKE=${novaos-flake}
      export NOVA_MAKE_ACCOUNT=${../apps/nova-os-setup/nova-os-make-account.sh}
    '' + builtins.readFile ../apps/nova-os-setup/nova-os-install.sh;
    checkPhase = "";
  };

  nova-os-setup = pkgs.stdenvNoCC.mkDerivation {
    pname = "nova-os-setup";
    version = "0.1";
    src = ../apps/nova-os-setup;
    nativeBuildInputs = [ pkgs.wrapGAppsHook3 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk3 pkgs.glib ];
    dontBuild = true;
    installPhase = ''
      install -Dm755 nova-os-setup.py $out/bin/nova-os-setup
      substituteInPlace $out/bin/nova-os-setup --replace-fail '#!/usr/bin/env python3' '#!${python}/bin/python3'
    '';
    preFixup = ''
      gappsWrapperArgs+=(
        --prefix PATH : ${lib.makeBinPath [ pkgs.util-linux pkgs.speechd (pkgs.callPackage ../pkgs/linda-speak.nix { }) pkgs.networkmanager pkgs.getent ]}
        --set NOVA_INSTALL ${nova-os-install}/bin/nova-os-install
        --set NOVA_SYSTEM "${if config.nova.setupSystem == null then "" else config.nova.setupSystem}"
      )
    '';
  };
in
{
  options.nova.setupSystem = lib.mkOption {
    type = lib.types.nullOr lib.types.package; default = null;
    description = "A built Nova OS to copy in place of downloading and building it.";
  };

  config = {
  environment.systemPackages = [ nova-os-setup nova-os-install ];

  # The stick carries Setup only: Nova OS and the ticked apps download during Setup.
  nix.settings.experimental-features = [ "nix-command" "flakes" ];

  # Setup opens by itself once the live desktop starts.
  environment.etc."xdg/autostart/nova-os-setup.desktop".text = ''
    [Desktop Entry]
    Type=Application
    Name=Nova OS Setup
    Exec=${nova-os-setup}/bin/nova-os-setup
  '';
  };
}
