{ config, pkgs, lib, ... }:
# Downloads the apps ticked in Nova OS Setup, on the first start with internet. The USB stick
# carries only the base system; this rebuilds it from /etc/nova-os, where apps.json lists the apps.
let
  linda-speak = pkgs.callPackage ../pkgs/linda-speak.nix { };
  ids = map (a: a.id) (builtins.filter (a: !(a.core or false)) (import ../apps-catalogue.nix { inherit pkgs lib; }));

  # Adds or removes an app after Setup: edits /etc/nova-os/apps.json and runs the same download.
  # Asks for the password through pkexec, as Windows asks for an administrator.
  #   nova-os-apps-change add|remove <id>   set <id,id,...>   list   known
  appsChange = pkgs.writeShellApplication {
    name = "nova-os-apps-change";
    runtimeInputs = [ pkgs.jq pkgs.coreutils pkgs.systemd ];
    text = ''
      f=/etc/nova-os/apps.json
      verb=''${1:-list}
      if [ "$verb" = list ]; then jq -r '.[]' "$f"; exit 0; fi
      if [ "$verb" = known ]; then printf '%s\n' ${toString ids}; exit 0; fi
      id=''${2-}
      [ -n "$id" ] || [ "$verb" = set ] || { echo "usage: nova-os-apps-change add|remove <app id>" >&2; exit 2; }
      IFS=, read -ra wanted <<< "$id"
      for one in "''${wanted[@]}"; do
        known=" ${toString ids} "; case "$known" in *" $one "*) ;; *) echo "No app called $one" >&2; exit 2 ;; esac
      done
      if [ "$(id -u)" != 0 ]; then exec /run/wrappers/bin/pkexec "$(readlink -f "$0")" "$verb" "$id"; fi
      case "$verb" in
        set) jq -n --arg l "$id" '$l | split(",") | map(select(length > 0)) | unique' > "$f.new" ;;
        add) jq --arg i "$id" '. + [$i] | unique' "$f" > "$f.new" ;;
        remove) jq --arg i "$id" 'map(select(. != $i))' "$f" > "$f.new" ;;
        *) echo "usage: nova-os-apps-change add|remove <app id> | set <id,id,...>" >&2; exit 2 ;;
      esac
      mkdir -p /var/lib/nova-os
      # The list the running system was built from, to go back to if the new one fails to build.
      # Installs from before this existed: the list in use now is the good one when it finished.
      if [ ! -e /var/lib/nova-os/apps-good.json ] && [ -e /var/lib/nova-os/apps-done ] &&
         [ ! -e /var/lib/nova-os/apps-failed ]; then
        cp "$f" /var/lib/nova-os/apps-good.json
      fi
      mv "$f.new" "$f"
      touch /var/lib/nova-os/apps-changed
      rm -f /var/lib/nova-os/apps-done /var/lib/nova-os/apps-failed
      systemctl start --no-block nova-os-apps.service
    '';
  };
in
{
  environment.systemPackages = [ appsChange ];

  systemd.services.nova-os-apps = {
    description = "Nova OS: download the apps chosen in Setup";
    unitConfig.ConditionPathExists = "!/var/lib/nova-os/apps-done";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    path = [ config.system.build.nixos-rebuild config.nix.package pkgs.networkmanager pkgs.coreutils pkgs.git
             pkgs.util-linux pkgs.gawk pkgs.libnotify linda-speak ];
    # A rebuild switches the running system; this unit must not be restarted by its own switch.
    restartIfChanged = false;
    # No Restart= loop: a list that fails to build used to be retried every 5 minutes for ever,
    # a full rebuild each time. The script retries a network failure itself, then gives up.
    serviceConfig.Type = "oneshot";
    script = ''
      set -o pipefail
      state=/var/lib/nova-os
      mkdir -p $state
      # Tells whoever is signed in, in a notification and in Alan's voice.
      tell() {
        for uid in $(loginctl list-users --no-legend 2>/dev/null | awk '{print $1}'); do
          [ "$uid" -ge 1000 ] 2>/dev/null || continue
          [ -S "/run/user/$uid/bus" ] || continue
          u=$(id -nu "$uid") || continue
          runuser -u "$u" -- env XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
            notify-send -i system-software-install "Nova OS" "$1" >/dev/null 2>&1 || true
          runuser -u "$u" -- env XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
            linda-speak "$1" >/dev/null 2>&1 || true
        done
      }
      # No apps on the first start: nothing to download. After a removal there is a rebuild to do.
      if [ "$(tr -d ' \n' < /etc/nova-os/apps.json)" = "[]" ] && [ ! -e $state/apps-changed ]; then
        cp /etc/nova-os/apps.json $state/apps-good.json
        touch $state/apps-done
        exit 0
      fi
      if ! nm-online -q -t 60; then
        tell "Your apps download as soon as Nova OS is connected to the internet."
        until nm-online -q -t 60; do sleep 30; done
      fi
      # One rebuild at a time: Nova OS Update takes the same lock.
      exec 9>/run/nova-os-rebuild.lock
      flock 9
      tell "Downloading your apps. Nova OS tells you when they are ready."
      ok=
      for attempt in 1 2 3; do
        # Apps changed again while this ran (Settings, Apps): build once more with the new list.
        before=$(sha256sum /etc/nova-os/apps.json)
        # Build and make it the system that starts next (the part that can fail), then switch to
        # it now. A service that does not restart cleanly in the switch is no failed app install:
        # the apps are built and in the system that starts next.
        if nixos-rebuild boot --flake path:/etc/nova-os#nova 2>&1 | tee $state/apps-last.log; then
          /nix/var/nix/profiles/system/bin/switch-to-configuration test 2>&1 | tee -a $state/apps-last.log ||
            echo "Some parts start with the next restart."
          if [ "$(sha256sum /etc/nova-os/apps.json)" = "$before" ]; then ok=1; break; fi
          continue
        fi
        echo "Attempt $attempt failed"
        # A download that broke off is worth another try; a build that cannot work is not, but
        # three tries cost little next to never stopping.
        [ "$attempt" = 3 ] || sleep 120
      done
      if [ -n "$ok" ]; then
        cp /etc/nova-os/apps.json $state/apps-good.json
        rm -f $state/apps-changed $state/apps-failed
        touch $state/apps-done
        tell "Your apps are installed."
        exit 0
      fi
      # The new list did not build. Put the list back to the one this system was built from, so
      # the next update (which builds apps.json too) is not stopped by the same broken app.
      tail -n 40 $state/apps-last.log > $state/apps-failed
      if [ -s $state/apps-good.json ]; then
        cp $state/apps-good.json /etc/nova-os/apps.json
      fi
      rm -f $state/apps-changed
      touch $state/apps-done
      tell "Your apps could not be installed, so nothing was changed. Check the internet and try again in Settings, Apps. Super Shift R makes an error report."
      exit 1
    '';
  };
  # A timer, so the desktop does not wait for the download at start-up.
  systemd.timers.nova-os-apps = {
    wantedBy = [ "timers.target" ];
    timerConfig.OnBootSec = "1min";
  };
}
