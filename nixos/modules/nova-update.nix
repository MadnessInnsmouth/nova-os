{ config, pkgs, lib, ... }:
# Nova OS Update and error reports. Both reach private GOONERS-LLC repositories with keys that
# are never committed: they sit in nixos/secrets/ (ignored by git), go into the image when the
# stick is built on the owner's computer, and Setup and updates keep them in /etc/nova-os/secrets.
#   secrets/update_key  read-only deploy key of GOONERS-LLC/nova-os (Nova OS Update)
#   secrets/report_key  write deploy key of GOONERS-LLC/nova-os-reports (error reports)
let
  # Where updates come from: repository, tested branch, untested branch. release.sh moves
  # nova-release only after every test passes; the untested branch is for "install anyway".
  updateSource = "git@github.com:GOONERS-LLC/nova-os.git nova-release main";
  secret = name: ../secrets + "/${name}";
  has = name: builtins.pathExists (secret name);

  nova-update = pkgs.writeShellApplication {
    name = "nova-update";
    runtimeInputs = [ pkgs.git pkgs.openssh pkgs.coreutils pkgs.rsync pkgs.networkmanager pkgs.util-linux
                      config.system.build.nixos-rebuild config.nix.package ];
    text = builtins.readFile ../scripts/nova-update.sh;
    checkPhase = "";
  };
in
{
  environment.systemPackages = [ nova-update ];

  # GitHub's published host key, so the keys only ever talk to the real github.com.
  programs.ssh.knownHosts."github.com".publicKey =
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl";

  environment.etc."nova-os-keys/update-source".text = updateSource + "\n";
  environment.etc."nova-os-keys/update_key" = lib.mkIf (has "update_key") {
    source = secret "update_key"; mode = "0400";
  };
  # Error reports are made by the signed-in owner, so the wheel group may read this one.
  environment.etc."nova-os-keys/report_key" = lib.mkIf (has "report_key") {
    source = secret "report_key"; mode = "0440"; group = "wheel";
  };

  # Daily, on the charger: download and install the newest Nova OS.
  systemd.services.nova-update = {
    description = "Nova OS Update";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    restartIfChanged = false;  # it switches the system itself
    serviceConfig = { Type = "oneshot"; ExecStart = "${nova-update}/bin/nova-update --auto"; };
  };
  systemd.timers.nova-update = {
    wantedBy = [ "timers.target" ];
    timerConfig = { OnBootSec = "20min"; OnUnitActiveSec = "1d"; Persistent = true; RandomizedDelaySec = "1h"; };
  };
}
