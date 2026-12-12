#!/usr/bin/env bash
# Nova OS Update: the newest Nova OS from GitHub, then a rebuild (as Windows Update does).
#   nova-update           update now (asks for the password through pkexec)
#   nova-update --check   only say whether a newer Nova OS is ready
#   nova-update --auto    the daily timer: only on the charger, quietly
#   nova-update --untested  the newest work before its tests have passed, for owners who accept
#                           the risk (a failed build still rolls back; a bad one can be undone by
#                           picking the older Nova OS in the start menu)
# The source (repository and branch) is in /etc/nova-os-keys/update-source; the read-only key in
# /etc/nova-os-keys/update_key. The owner's app list (apps.json) and keys (secrets/) are kept.
# For the laptop test (root only; pkexec clears them): NOVA_UPDATE_SOURCE "<repo> <branch>",
# NOVA_UPDATE_KEY, NOVA_REBUILD (the rebuild command).
set -euo pipefail
mode=${1:-now}
if [ "$(id -u)" != 0 ]; then exec /run/wrappers/bin/pkexec "$(readlink -f "$0")" "$@"; fi
KEY=${NOVA_UPDATE_KEY:-/etc/nova-os-keys/update_key}
FLAKE=/etc/nova-os
STATE=/var/lib/nova-os
mkdir -p "$STATE"
[ -r "$KEY" ] || { echo "This copy of Nova OS has no update key, so it cannot download updates."; exit 3; }
read -r repo branch untested <<< "${NOVA_UPDATE_SOURCE:-$(cat /etc/nova-os-keys/update-source)}"

if [ "$mode" = --untested ]; then branch=${untested:-$branch}; fi
if [ "$mode" = --auto ]; then
  # Rebuilding takes power: on battery the timer waits for the next day on the charger.
  charger=0 battery=0
  for ps in /sys/class/power_supply/*; do
    case "$(cat "$ps/type" 2>/dev/null)" in
      Mains|USB|USB_C|USB_PD) [ "$(cat "$ps/online" 2>/dev/null)" = 1 ] && charger=1 ;;
      Battery) battery=1 ;;
    esac
  done
  [ "$charger" = 1 ] || [ "$battery" = 0 ] || { echo "On battery: the update waits for the charger."; exit 0; }
fi
case "$repo" in /*) ;; *) nm-online -q -t 30 || { echo "No internet. Connect to Wi-Fi and try again."; exit 4; } ;; esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
install -m 600 "$KEY" "$tmp/key"
export GIT_SSH_COMMAND="ssh -i $tmp/key -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=20"
echo "Checking for a newer Nova OS"
git clone -q --depth 1 --branch "$branch" "$repo" "$tmp/src" ||
  { echo "Could not reach the Nova OS updates. Try again later."; exit 5; }
new=$(git -C "$tmp/src" rev-parse HEAD)
old=$(cat "$STATE/update-commit" 2>/dev/null || echo none)
if [ "$new" = "$old" ]; then echo "Nova OS is up to date."; exit 0; fi
[ "$mode" = --untested ] && echo "This update has not passed the Nova OS tests yet."
if [ "$mode" = --check ]; then echo "A newer Nova OS is ready (${new:0:7})."; exit 0; fi

echo "Updating Nova OS to ${new:0:7}. This can take a while; keep the computer on."
# One rebuild at a time: the app download (nova-os-apps) takes the same lock. Two rebuilds at once
# fought over /etc/nova-os and the system profile.
exec 9>/run/nova-os-rebuild.lock
if ! flock -n 9; then echo "Apps are being installed; the update waits for them to finish."; flock 9; fi
rsync -a --checksum --delete "$FLAKE/" "$STATE/flake-before/"
rsync -a --checksum --delete --exclude /apps.json --exclude /secrets/ --exclude /machine.nix "$tmp/src/nixos/" "$FLAKE/"
# Build the new Nova OS and make it the one that starts next. Only this part can fail the update:
# when it does, nothing on the computer has changed.
rebuild() {
  if [ -n "${NOVA_REBUILD:-}" ]; then
    # shellcheck disable=SC2086  # the laptop test's stand-in command, words and all
    $NOVA_REBUILD; return
  fi
  nixos-rebuild boot --flake "path:$FLAKE#nova"
}
if rebuild; then
  echo "$new" > "$STATE/update-commit"
  if [ "$mode" = --auto ] || [ -n "${NOVA_REBUILD:-}" ]; then
    # The daily update never switches the running desktop under the owner (that restarted
    # NetworkManager and the screen reader's keyboard service mid-session); it starts with the
    # next restart, as Windows Update does.
    echo "Nova OS is updated. The new version starts the next time the computer restarts."
  else
    # Asked for now: switch to it at once. A service that does not restart cleanly is no failed
    # update: the new Nova OS is already built and is the one that starts next.
    /nix/var/nix/profiles/system/bin/switch-to-configuration test ||
      echo "Some parts of the new version start with the next restart."
    echo "Nova OS is updated."
  fi
else
  # The running system is unchanged; put the settings back so app changes still build.
  rsync -a --checksum --delete "$STATE/flake-before/" "$FLAKE/"
  echo "The update could not be installed. Nova OS is unchanged. Make an error report (Super+Shift+R)."
  exit 6
fi
