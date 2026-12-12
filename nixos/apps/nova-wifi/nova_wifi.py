#!/usr/bin/env python3
"""Nova Wi-Fi: join a Wi-Fi network, read by Linda.

The installed Nova OS had no way to join a new network that a screen reader could use: Settings
opened nm-connection-editor, which edits saved networks but cannot look for or join one. This is
Nova OS Setup's Wi-Fi page on its own: the networks, strongest first, a password box and Connect.
A network already saved connects without asking for the password again.
The owner is in the networkmanager group (nova-os-make-account.sh), so nmcli needs no password.
"""
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402


def say(text):
    try:
        subprocess.Popen(["linda-speak", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def nmcli(*args, timeout=45):
    try:
        return subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def split(line):
    """nmcli -t fields: ':' separates them and '\\:' is a colon inside one."""
    parts = line.replace("\\:", "\0").split(":")
    return [p.replace("\0", ":") for p in parts]


def current():
    r = nmcli("-t", "-f", "ACTIVE,SSID", "device", "wifi", "list", "--rescan", "no", timeout=10)
    for line in (r.stdout if r else "").splitlines():
        f = split(line)
        if len(f) >= 2 and f[0] == "yes" and f[1]:
            return f[1]
    return None


def saved():
    r = nmcli("-t", "-f", "NAME,TYPE", "connection", "show", timeout=10)
    names = set()
    for line in (r.stdout if r else "").splitlines():
        f = split(line)
        if len(f) >= 2 and f[1] == "802-11-wireless":
            names.add(f[0])
    return names


class WiFi(Gtk.Window):
    def __init__(self):
        super().__init__(title="Wi-Fi")
        self.set_default_size(560, 520)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", Gtk.main_quit)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=18)
        self.add(box)
        title = Gtk.Label(xalign=0)
        title.set_markup("<span size='x-large' weight='bold'>Wi-Fi</span>")
        box.pack_start(title, False, False, 0)
        self.status = Gtk.Label(label="Looking for networks", xalign=0, wrap=True)
        box.pack_start(self.status, False, False, 0)
        self.nets = Gtk.ListBox()
        self.nets.get_accessible().set_name("Wi-Fi networks")
        self.nets.connect("row-activated", lambda *_: self.pw.grab_focus())
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.add(self.nets)
        box.pack_start(scroller, True, True, 0)
        box.pack_start(Gtk.Label(label="Password (leave empty for a saved or open network)", xalign=0), False, False, 0)
        self.pw = Gtk.Entry(visibility=False, input_purpose=Gtk.InputPurpose.PASSWORD)
        self.pw.get_accessible().set_name("Wi-Fi password")
        self.pw.connect("activate", lambda *_: self.join())
        box.pack_start(self.pw, False, False, 0)
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        again = Gtk.Button.new_with_mnemonic("_Look again")
        again.connect("clicked", lambda *_: self.scan())
        self.connect_button = Gtk.Button.new_with_mnemonic("C_onnect")
        self.connect_button.connect("clicked", lambda *_: self.join())
        close = Gtk.Button.new_with_mnemonic("_Close")
        close.connect("clicked", lambda *_: self.destroy())
        for b in (again, self.connect_button, close):
            row.pack_start(b, False, False, 0)
        box.pack_start(row, False, False, 0)
        self.show_all()
        self.nets.grab_focus()
        self.scan()

    def scan(self):
        self.status.set_text("Looking for networks")
        say("Wi-Fi. Looking for networks")
        nmcli("radio", "wifi", "on", timeout=10)

        def work():
            r = nmcli("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "yes")
            nets = {}
            for line in (r.stdout if r else "").splitlines():
                f = split(line)
                if len(f) < 3 or not f[0]:
                    continue
                signal = int(f[1]) if f[1].isdigit() else 0
                if f[0] not in nets or nets[f[0]][0] < signal:
                    nets[f[0]] = (signal, f[2])
            GLib.idle_add(self.fill, sorted(nets.items(), key=lambda kv: -kv[1][0]), current(), saved())
        threading.Thread(target=work, daemon=True).start()

    def fill(self, nets, now, known):
        for row in self.nets.get_children():
            self.nets.remove(row)
        for ssid, (signal, security) in nets:
            notes = [f"{signal}% signal"]
            if ssid == now:
                notes.insert(0, "connected")
            elif ssid in known:
                notes.append("saved")
            elif security not in ("", "--"):
                notes.append("needs a password")
            row = Gtk.ListBoxRow()
            row.add(Gtk.Label(label=f"{ssid}  ({', '.join(notes)})", xalign=0, margin=6))
            row.ssid = ssid
            row.known = ssid in known
            self.nets.add(row)
        self.nets.show_all()
        if nets:
            first = self.nets.get_row_at_index(0)
            self.nets.select_row(first)
            # Keyboard focus on the strongest network, unless the owner is typing the password:
            # the list was empty when the window opened, so focus had moved on to Look again.
            if not self.pw.has_focus():
                first.grab_focus()
            text = f"{len(nets)} networks found, strongest first."
        else:
            text = "No Wi-Fi networks found. Press Look again. If it stays empty, restart the computer."
        if now:
            text = f"Connected to {now}. " + text
        self.status.set_text(text)
        say(text)
        return False

    def join(self):
        row = self.nets.get_selected_row()
        if row is None:
            self.status.set_text("Choose a network first.")
            say("Choose a network first.")
            return
        ssid, pw, known = row.ssid, self.pw.get_text(), row.known
        self.connect_button.set_sensitive(False)
        self.status.set_text(f"Connecting to {ssid}")
        say(f"Connecting to {ssid}")

        def work():
            if known and not pw:
                r = nmcli("connection", "up", "id", ssid, timeout=60)
            else:
                r = nmcli("device", "wifi", "connect", ssid, *(["password", pw] if pw else []), timeout=60)
            ok = r is not None and r.returncode == 0
            GLib.idle_add(self.joined, ssid, ok)
        threading.Thread(target=work, daemon=True).start()

    def joined(self, ssid, ok):
        self.connect_button.set_sensitive(True)
        if ok:
            self.pw.set_text("")
            text = f"Connected to {ssid}. It connects by itself from now on."
        else:
            text = "Could not connect. Check the password and press Connect again."
            self.pw.grab_focus()
        self.status.set_text(text)
        say(text)
        return False


def main():
    WiFi()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
