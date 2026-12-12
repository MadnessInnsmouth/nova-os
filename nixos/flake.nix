{
  description = "Nova OS on NixOS + MATE (X11)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    linda.url = "github:Mudb0y/linda";
  };

  outputs = { self, nixpkgs, linda, ... }@inputs:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in {
      nixosConfigurations.spike-vm = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit inputs; };
        modules = [ ./hosts/spike-vm.nix ];
      };

      # The owner's laptop (ASUS Vivobook S 16), Nova OS.
      nixosConfigurations.nova = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit inputs; };
        modules = [ ./hosts/laptop.nix ];
      };

      # The Nova OS Setup USB stick: build with
      #   nix build .#nixosConfigurations.installer.config.system.build.isoImage
      nixosConfigurations.installer = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = {
          inherit inputs;
          novaos-system = self.nixosConfigurations.nova.config.system.build.toplevel;
          novaos-flake = self;
        };
        modules = [ ./hosts/installer.nix ];
      };

      # The apps on their own, to build or try one without a whole system:
      #   nix build .#novatation
      packages.${system} =
        let unfreePkgs = import nixpkgs { inherit system; config.allowUnfree = true; };
        in {
          novatation = unfreePkgs.callPackage ./pkgs/novatation.nix { };
          clipboard-history = unfreePkgs.callPackage ./pkgs/clipboard-history.nix { };
          claude-desktop = unfreePkgs.callPackage ./pkgs/claude-desktop.nix { };
          # Every app in the Setup list, built together: nix build .#all-apps
          all-apps = unfreePkgs.symlinkJoin {
            name = "nova-os-all-apps";
            paths = nixpkgs.lib.concatMap (app: (app.config.environment or { }).systemPackages or [ ])
              (import ./apps-catalogue.nix { pkgs = unfreePkgs; lib = nixpkgs.lib; });
          };
        };

      checks.${system} = {
        spike = pkgs.testers.runNixOSTest (import ./tests/spike.nix { inherit inputs; });
        # The EFI partition is found on any computer, and a missing one never stops the start.
        esp = pkgs.testers.runNixOSTest (import ./tests/esp.nix { });
        # The installed laptop system: account, Linda, renames, Nova OS Update, error reports.
        laptop = pkgs.testers.runNixOSTest (import ./tests/laptop.nix { inherit inputs; });
        setup = pkgs.testers.runNixOSTest (import ./tests/setup.nix {
          inherit inputs;
          novaos-system = self.nixosConfigurations.nova.config.system.build.toplevel;
          novaos-flake = self;
        });
      };
    };
}
