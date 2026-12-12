#!/usr/bin/env bash
# Nova OS Problem Report (in the menu): writes what is going on to nova-os-report.txt on the
# Desktop and, if a USB stick is plugged in, onto the stick too, so it can be read from Windows.
u=$(id -un); out="$HOME/Desktop/nova-os-report.txt"
mkdir -p "$HOME/Desktop"
linda-speak "Making a problem report. This takes a few seconds."
{
  echo "=== Nova OS problem report, $(date)"
  echo "system: $(readlink /run/current-system)"; echo "kernel: $(uname -r)"
  echo "apps chosen: $(tr -d '\n' < /etc/nova-os/apps.json 2>/dev/null)"
  echo "app download: $(systemctl is-active nova-os-apps 2>&1), done: $([ -e /var/lib/nova-os/apps-done ] && echo yes || echo no)"
  if [ -s /var/lib/nova-os/apps-failed ]; then
    echo; echo "--- the last app change failed (the list was put back); its log ends:"
    cut -c1-220 /var/lib/nova-os/apps-failed
  fi
  echo; echo "--- running programs (newest first)"
  ps -u "$u" -o pid,etime,rss,comm,args --sort=-start_time 2>/dev/null | cut -c1-200 | head -60
  echo; echo "--- Linda and speech"; pgrep -af 'linda|piper|speech-dispatcher' | cut -c1-160
  echo; echo "--- Nova"; pgrep -af '/nova' | cut -c1-160; tail -n 30 "$HOME/nova_debug.log" 2>/dev/null
  echo; echo "--- keyboards"; grep -E '^N: Name=' /proc/bus/input/devices 2>&1
  echo; echo "--- screen brightness"
  for b in /sys/class/backlight/*; do echo "$b: now $(cat "$b/brightness") max $(cat "$b/max_brightness")"; done
  cat /proc/cmdline
  echo; echo "--- user services"; systemctl --user --failed --no-legend --no-pager 2>&1
  systemctl --user is-active novadrop novaos-piper 2>&1
  echo; echo "--- failed system services"; systemctl --failed --no-legend --no-pager 2>&1
  echo; echo "--- boot time"; systemd-analyze 2>&1; systemd-analyze blame --no-pager 2>&1 | head -12
  echo; echo "--- this session's errors"; journalctl --user -b -p warning --no-pager 2>&1 | tail -60 | cut -c1-220
  echo; echo "--- system errors"; journalctl -b -p err --no-pager 2>&1 | tail -40 | cut -c1-220
} > "$out" 2>&1
where="your Desktop"
for stick in /run/media/"$u"/*/ /media/"$u"/*/; do
  [ -w "$stick" ] && cp "$out" "$stick/nova-os-report.txt" && sync && where="your Desktop and the USB stick"
done
if novaos-report-upload "$out" problem-report 2>/dev/null; then where="$where, and sent for fixing"; fi
linda-speak "Problem report saved to $where."
notify-send -i dialog-information "Problem report saved" "nova-os-report.txt is on $where." 2>/dev/null || true
