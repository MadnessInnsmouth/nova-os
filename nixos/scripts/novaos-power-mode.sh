#!/usr/bin/env bash
# Nova OS power modes: everything flat out on the charger, everything frugal on battery.
# Runs as root from novaos-power-mode.service, which a udev rule starts whenever the charger is
# plugged in or out, and at start-up and after waking from sleep.
#
#   novaos-power-mode            apply the mode for the current power source
#   novaos-power-mode ac|battery force one (for testing)
#   novaos-power-mode status
#   novaos-power-mode watch      the service: the mode for the power source, and the power profile
#                                  for the load (novaos-power-mode.service)
#
# The profile follows what the computer is doing, on the charger too. Light work (Discord, a
# browser, music) runs on power-saver: the laptop's quiet fan mode and a frugal CPU. Sustained
# load moves it to balanced, heavy load (or Game Mode) to performance on the charger, and it
# drops back once the load has eased off for a while.
#
# Off switch: Settings > System > "Switch power mode with the charger" (/etc/novaos/power-auto-off).
# DRY_RUN=1 prints what would change; SYS=<dir> reads a fake /sys (both for testing).
set -u
SYS="${SYS:-/sys}"
STATE=/var/lib/novaos/power
OFF_FLAG=/etc/novaos/power-auto-off

act() {  # act <description> <command...>
  local what=$1; shift
  if [ "${DRY_RUN:-0}" = 1 ]; then echo "would: $what"; return 0; fi
  "$@" >/dev/null 2>&1 || true
}
write() {  # write <value> <file>
  [ -w "$2" ] || [ "${DRY_RUN:-0}" = 1 ] || return 0
  [ -e "$2" ] || return 0
  if [ "${DRY_RUN:-0}" = 1 ]; then echo "would: $1 > ${2#$SYS}"; return 0; fi
  echo "$1" > "$2" 2>/dev/null || true
}

# On the charger: any mains or USB-C supply online. A PC with no battery counts as on the charger.
on_charger() {
  local ps have_battery=0
  for ps in "$SYS"/class/power_supply/*; do
    [ -e "$ps/type" ] || continue
    case "$(cat "$ps/type")" in
      Mains|USB|USB_C|USB_PD) [ "$(cat "$ps/online" 2>/dev/null)" = 1 ] && return 0 ;;
      Battery) [ "$(cat "$ps/scope" 2>/dev/null)" = Device ] || have_battery=1 ;;
    esac
  done
  [ "$have_battery" = 0 ]
}

# Each logged-in desktop user's session-side changes (AirPlay receiver, screen brightness).
for_each_user() {  # for_each_user <command...>
  local uid user
  for uid in $(loginctl list-users --no-legend 2>/dev/null | awk '{print $1}'); do
    [ "$uid" -ge 1000 ] 2>/dev/null || continue
    user=$(id -nu "$uid" 2>/dev/null) || continue
    [ -S "/run/user/$uid/bus" ] || continue
    act "$* for $user" runuser -u "$user" -- env XDG_RUNTIME_DIR="/run/user/$uid" \
      DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" "$@"
  done
}

ac_mode() {
  echo "mode: charger (full speed only when a job needs it, quiet fans otherwise)"
  # CPU: boost allowed, balanced energy preference: Discord or Chrome no longer spin the fans up.
  write 0 "$SYS/devices/system/cpu/intel_pstate/no_turbo"
  for f in "$SYS"/devices/system/cpu/cpufreq/policy*/energy_performance_preference; do write balance_performance "$f"; done
  # Wi-Fi at full speed, no power saving between packets.
  for dev in $(ls "$SYS/class/net" 2>/dev/null); do
    [ -d "$SYS/class/net/$dev/wireless" ] && act "wifi $dev power save off" iw dev "$dev" set power_save off
  done
  # Sound card always awake (no pop or delay before Linda speaks).
  write 0 "$SYS/module/snd_hda_intel/parameters/power_save"
  # The PCIe link policy is not touched (see battery_mode).
  # Devices awake.
  for f in "$SYS"/bus/usb/devices/*/power/control; do write on "$f"; done
  for f in "$SYS"/bus/pci/devices/*/power/control; do write on "$f"; done
  act "kernel writeback normal" sysctl -q vm.dirty_writeback_centisecs=500
  # Window shadows and fades back on.
  for_each_user gsettings set org.mate.Marco.general compositing-manager true
  # Session: the screen back to where it was, AirPlay receiver back on if it was enabled.
  if [ -f "$STATE/brightness" ] && command -v brightnessctl >/dev/null 2>&1; then
    act "restore brightness" brightnessctl -q set "$(cat "$STATE/brightness")"
    [ "${DRY_RUN:-0}" = 1 ] || rm -f "$STATE/brightness"
  fi
  for_each_user sh -c 'systemctl --user is-enabled -q airplay-receiver.service && systemctl --user start airplay-receiver.service'
}

battery_mode() {
  echo "mode: battery (maximum efficiency)"
  # CPU: no turbo bursts, strongest power-saving energy preference.
  write 1 "$SYS/devices/system/cpu/intel_pstate/no_turbo"
  for f in "$SYS"/devices/system/cpu/cpufreq/policy*/energy_performance_preference; do write power "$f"; done
  # Wi-Fi power saving stays OFF on battery too. wifi.nix turns it off on purpose: the RTL8852BE
  # (and other cards) drop the connection or stop answering with it on. This used to turn it back
  # on every 10 minutes on battery, undoing that fix.
  # Sound card sleeps after 10 s of silence.
  write 10 "$SYS/module/snd_hda_intel/parameters/power_save"
  # The PCIe link policy (ASPM) is left as the firmware set it. "powersave" here re-enabled the link
  # power saving that wifi.nix turns off for the Wi-Fi card, and that the NVMe disk behind Intel VMD
  # loses interrupts with.
  # USB devices sleep when idle, except keyboards and mice (interface class 03), so typing never lags,
  # and Bluetooth (class e0, the RTL8852BE's Bluetooth is on USB), which drops headphones otherwise.
  for dev in "$SYS"/bus/usb/devices/*; do
    [ -e "$dev/power/control" ] || continue
    if grep -qsE '^(03|e0)$' "$dev"/*/bInterfaceClass "$dev/bDeviceClass"; then write on "$dev/power/control"
    else write auto "$dev/power/control"; fi
  done
  # PCI devices sleep when idle, except storage (class 01: the NVMe disk and the VMD controller it
  # sits behind), network (class 02: Wi-Fi, Ethernet) and PCI bridges (06: the ports those hang
  # off). Those stay awake: they are the ones that time out or vanish after runtime power saving.
  for dev in "$SYS"/bus/pci/devices/*; do
    [ -e "$dev/power/control" ] || continue
    case "$(cat "$dev/class" 2>/dev/null)" in
      0x01*|0x02*|0x06*) write on "$dev/power/control" ;;
      *) write auto "$dev/power/control" ;;
    esac
  done
  # Fewer disk wake-ups.
  act "kernel writeback every 15 s" sysctl -q vm.dirty_writeback_centisecs=1500
  # No window shadows or fades: the GPU stays idle when nothing on screen moves.
  for_each_user gsettings set org.mate.Marco.general compositing-manager false
  # Brightness is left alone on battery: the user wants full brightness (removed the 40% cap).
  for_each_user systemctl --user stop airplay-receiver.service
}

# --- load-following power profile ----------------------------------------------------------------
cpu_sample() { awk '/^cpu / {print $2+$3+$4+$6+$7+$8, $5}' /proc/stat; }

profile_set() {
  [ "$(powerprofilesctl get 2>/dev/null)" = "$1" ] && return 0
  act "power profile $1" powerprofilesctl set "$1"
  echo "profile: $1 (load $2%)"
}

watch() {
  local charger="" was="" busy idle b0 i0 b1 i1 load want="power-saver" since_up=0 since_down=0 applied=0 now
  read -r b0 i0 <<< "$(cpu_sample)"
  while true; do
    sleep 3
    now=$(date +%s)
    if [ -f "$OFF_FLAG" ]; then continue; fi
    # The power source changed (or every 10 minutes, as waking from sleep resets some devices).
    if on_charger; then charger=ac; else charger=battery; fi
    if [ "$charger" != "$was" ] || [ $((now - applied)) -ge 600 ]; then
      if [ "$charger" = ac ]; then ac_mode; else battery_mode; fi
      was=$charger applied=$now since_up=0 since_down=0
      want=power-saver
    fi
    read -r b1 i1 <<< "$(cpu_sample)"
    busy=$((b1 - b0)); idle=$((i1 - i0)); b0=$b1; i0=$i1
    load=$(( (busy + idle) > 0 ? 100 * busy / (busy + idle) : 0 ))
    # Game Mode, or an app holding a profile, decides for itself.
    if [ -e /tmp/nova_game_mode ] || powerprofilesctl list-holds 2>/dev/null | grep -q .; then continue; fi
    # Seconds the load has been high, or low, in a row.
    if [ "$load" -ge 30 ]; then since_up=$((since_up + 3)); since_down=0; else since_up=0; fi
    if [ "$load" -lt 15 ]; then since_down=$((since_down + 3)); fi
    if [ "$charger" = ac ]; then
      if [ "$load" -ge 60 ] && [ "$since_up" -ge 6 ]; then want=performance
      elif [ "$since_up" -ge 9 ] && [ "$want" = power-saver ]; then want=balanced
      elif [ "$since_down" -ge 30 ]; then want=power-saver
      fi
    else
      # On battery only a long, heavy job leaves power-saver, and never for performance.
      if [ "$load" -ge 70 ] && [ "$since_up" -ge 15 ]; then want=balanced
      elif [ "$since_down" -ge 20 ]; then want=power-saver
      fi
    fi
    profile_set "$want" "$load"
  done
}

case "${1:-apply}" in
  watch) watch ;;
  status) if on_charger; then echo charger; else echo battery; fi; [ -f "$OFF_FLAG" ] && echo "automatic switching is off"; exit 0 ;;
  ac) ac_mode ;;
  battery) battery_mode ;;
  apply)
    [ -f "$OFF_FLAG" ] && { echo "automatic switching is off"; exit 0; }
    # A charger flickering as it is plugged in sends several events; the last state wins.
    [ "${DRY_RUN:-0}" = 1 ] || sleep 1
    if on_charger; then ac_mode; else battery_mode; fi ;;
  *) echo "usage: novaos-power-mode [apply|ac|battery|status]" >&2; exit 2 ;;
esac
exit 0
