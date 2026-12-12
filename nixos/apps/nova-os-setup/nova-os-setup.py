#!/usr/bin/env python3
"""Nova OS Setup: puts Nova OS on this computer from the USB stick, beside Windows.

Seven pages: Welcome (checks the internet), Wi-Fi (only when offline and not on the stick), Where,
Apps, About you (name, user name, computer name, password),
Confirm, Installing. Every page is plain GTK, so Linda
reads it; each page also says what it is through Speech Dispatcher when it opens.
The work itself is nova-os-install, run as root through sudo (the live USB user has no password).
Nova OS downloads during Setup (the stick carries only Setup). Other apps are chosen at the first
sign-in (nova-first-apps), so Setup has no app page.

Test hooks: NOVA_SETUP_TEST=list prints the partitions Setup offers, one per line;
NOVA_SETUP_TEST=apps prints the app checkboxes.
"""
import json
import os
import re
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

INSTALLER = os.environ.get("NOVA_INSTALL", "nova-os-install")
CATALOGUE = os.environ.get("NOVA_APPS_CATALOGUE", "")
# The whole Nova OS system is on this stick (nova-os-install copies it without the internet).
ON_STICK = os.path.exists(os.environ.get("NOVA_SYSTEM") or "/nonexistent")
USER_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
HOST_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
RESERVED_USERS = {"root", "nixos", "nobody", "lightdm", "messagebus", "polkituser", "sshd", "daemon", "bin",
                  "users", "wheel", "admin", "nixbld", "systemd-network", "systemd-timesync", "rtkit"}
# NixOS's working sudo is the setuid wrapper in /run/wrappers. A plain "sudo" from the Nix store
# (it was first in PATH through the launcher) cannot gain root, so every Wi-Fi scan and the install
# failed with no message.
SUDO = "/run/wrappers/bin/sudo" if os.path.exists("/run/wrappers/bin/sudo") else "sudo"
REFUSED = {"ntfs", "vfat", "BitLocker", "exfat", "swap", "crypto_LUKS"}

CSS = b"""
window { background-color: #000000; color: #ffffff; }
.heading { font-size: 28px; font-weight: bold; }
.body { font-size: 15px; }
.warning { font-size: 15px; color: #ff6b5e; font-weight: bold; }
button.suggested-action { background: #DA291C; color: #ffffff; border: none; padding: 8px 18px; }
button.destructive-action { background: #DA291C; color: #ffffff; border: none; padding: 8px 18px; }
list, list row { background-color: #0d0d0d; color: #ffffff; }
list row:selected { background-color: #DA291C; }
progressbar progress { background-color: #DA291C; }
"""


def say(text):
    try:
        subprocess.Popen(["linda-speak", "-w", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def human(size):
    gb = size / 1e9
    return f"{gb:.0f} GB" if gb >= 1 else f"{size / 1e6:.0f} MB"


def partitions():
    """Where Setup may put Nova OS, best choice first: partitions that are ext4, empty, or labelled
    NovaOS; then whole disks (everything on them erased), for a computer with no
    such partition, such as a new disk or one with only Windows. Never the stick Setup runs from."""
    out = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,FSTYPE,LABEL,TYPE,PARTTYPE,MOUNTPOINTS,MODEL,TRAN,RM,HOTPLUG"],
                         capture_output=True, text=True, check=True).stdout
    found = []

    def tree(d):
        yield d
        for c in d.get("children") or []:
            yield from tree(c)

    disks = []
    windows = []

    def walk(devices, usb=False):
        for d in devices:
            if d.get("type") == "disk":
                # A USB or removable drive (a backup disk, a memory stick) is offered last and said
                # to be one, so a big external drive is never the choice made for the owner.
                usb = (d.get("tran") == "usb") or d.get("rm") in (True, "1", 1) or d.get("hotplug") in (True, "1", 1)
            d = dict(d, usb=usb)
            if d.get("type") == "disk" and d["size"] >= 30e9:
                inside = list(tree(d))
                stick = any((x.get("fstype") or "") == "iso9660" or (x.get("label") or "") == "NOVA_STICK"
                            for x in inside)
                in_use = any(m for x in inside for m in (x.get("mountpoints") or []) if m)
                if not stick and not in_use:
                    disks.append(dict(d, whole=True))
            if d.get("type") == "part":
                fstype = d.get("fstype") or ""
                label = d.get("label") or ""
                mounted = any(m for m in (d.get("mountpoints") or []) if m)
                esp = (d.get("parttype") or "").lower() == "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
                ours = label in ("NovaOS",)
                ok = ours or (fstype in ("", "ext4") and fstype not in REFUSED)
                if ok and not esp and not mounted and d["size"] >= 30e9:
                    found.append(d)
                elif fstype == "ntfs" and not mounted and d["size"] >= 30e9:
                    # Offered only as "Replace Windows", after the safe choices (BitLocker never).
                    windows.append(dict(d, windows=True))
            walk(d.get("children") or [], usb)

    walk(json.loads(out)["blockdevices"])
    found.sort(key=lambda d: (d.get("label") not in ("NovaOS",), -d["size"]))
    every = found + windows + disks
    # The computer's own disks first; anything on a USB drive after all of them, so it is never
    # the one chosen for the owner (the first entry is picked when the page opens).
    return [d for d in every if not d["usb"]] + [d for d in every if d["usb"]]


def catalogue():
    """The apps Setup offers: [{id, name, description, checked}], from apps-catalogue.nix."""
    if not CATALOGUE:
        return []
    with open(CATALOGUE) as f:
        return json.load(f)


def describe(d):
    usb = "On a USB drive. " if d.get("usb") else ""
    return usb + _describe(d)


def _describe(d):
    if d.get("windows"):
        return (f"Replace Windows: erase {d.get('label') or 'no name'}, {human(d['size'])}, NTFS, {d['path']}. "
                "Windows and every file on this partition are deleted")
    if d.get("whole"):
        return (f"Erase the whole disk {(d.get('model') or 'disk').strip()}, {human(d['size'])}, {d['path']}. "
                "Everything on it is deleted, Windows included")
    label = d.get("label") or "no name"
    fstype = d.get("fstype") or "empty"
    return f"{label}, {human(d['size'])}, {fstype}, {d['path']}"


class Setup(Gtk.Window):
    def __init__(self):
        super().__init__(title="Nova OS Setup")
        self.set_default_size(820, 640)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", Gtk.main_quit)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT)
        self.add(self.stack)
        self.choice = None
        self.online = False
        self.build_welcome()
        self.build_wifi()
        self.build_where()
        self.app_boxes = []  # no app page: apps are chosen at the first sign-in
        self.build_password()
        self.build_confirm()
        self.build_installing()
        self.show_all()
        self.go("welcome")
        self.check_online()
        GLib.timeout_add_seconds(3, self.check_online)

    # --- page helpers ------------------------------------------------------------------------
    def page(self, name, heading, body):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=36)
        title = Gtk.Label(label=heading, xalign=0)
        title.get_style_context().add_class("heading")
        box.pack_start(title, False, False, 0)
        text = Gtk.Label(label=body, xalign=0, wrap=True)
        text.get_style_context().add_class("body")
        box.pack_start(text, False, False, 0)
        self.stack.add_named(box, name)
        box.spoken = f"{heading}. {body}"
        return box

    def buttons(self, box, back, next_label, next_action, destructive=False):
        row = Gtk.Box(spacing=12, halign=Gtk.Align.END, valign=Gtk.Align.END, vexpand=True)
        if back:
            b = Gtk.Button.new_with_mnemonic("_Back")
            b.connect("clicked", lambda *_: self.go(back))
            row.pack_start(b, False, False, 0)
        n = Gtk.Button.new_with_mnemonic(next_label)
        n.get_style_context().add_class("destructive-action" if destructive else "suggested-action")
        n.connect("clicked", lambda *_: next_action())
        row.pack_start(n, False, False, 0)
        box.pack_end(row, True, True, 0)
        box.next_button = n
        return n

    def go(self, name):
        self.stack.set_visible_child_name(name)
        box = self.stack.get_child_by_name(name)
        if name == "where":
            self.fill_where()
        if name == "wifi":
            self.wifi_scan()
        if name == "confirm":
            where = (f"Setup will erase the whole disk {self.choice['path']} and put Nova OS on it. "
                     "Everything on that disk is deleted, Windows and its files included, and cannot be "
                     "brought back. " if self.choice.get("whole") else
                     f"Setup will erase the Windows partition {self.choice['path']} and put Nova OS on it. "
                     "Windows and every file on that partition are deleted and cannot be brought back. "
                     "Other partitions are not touched. " if self.choice.get("windows") else
                     f"Setup will erase {describe(self.choice)} and put Nova OS on it. Everything on that "
                     "partition is deleted. Windows and its files are not touched. ")
            self.confirm_text.set_text(
                where +
                f"Your user name is {self.user_name.get_text().strip()} and this computer is called "
                f"{self.host_name.get_text().strip()}. "
                + self.apps_summary())
            box.spoken = f"Ready to install. {self.confirm_text.get_text()} Press Erase and install to start."
        focus = getattr(box, "first_focus", None) or getattr(box, "next_button", None)
        if focus is not None:
            focus.grab_focus()
        say(box.spoken)

    # --- pages -------------------------------------------------------------------------------
    def build_welcome(self):
        box = self.page("welcome", "Welcome to Nova OS",
                        "Setup puts Nova OS on this computer, beside Windows. " + (
                            "It takes about 15 minutes. " if ON_STICK else
                            "It downloads Nova OS, so it needs the internet. It takes about 15 to 40 minutes. ") +
                        "Linda reads every page. Tab moves between buttons and Enter presses one.")
        self.net_label = Gtk.Label(label="Checking the internet", xalign=0, wrap=True)
        self.net_label.get_style_context().add_class("body")
        box.pack_start(self.net_label, False, False, 0)
        self.welcome_next = self.buttons(box, None, "_Connect to Wi-Fi", self.welcome_next_clicked)

    def welcome_next_clicked(self):
        # Nova OS on the stick: no internet needed. Without it, Setup downloads Nova OS.
        self.go("where" if self.online or ON_STICK else "wifi")

    # --- the internet ----------------------------------------------------------------------------
    def check_online(self):
        def work():
            ok = subprocess.run(["getent", "hosts", "cache.nixos.org"], capture_output=True).returncode == 0
            GLib.idle_add(self.set_online, ok)
        threading.Thread(target=work, daemon=True).start()
        return True

    def set_online(self, ok):
        if ok == self.online and self.net_label.get_text() != "Checking the internet":
            return False
        self.online = ok
        if ok:
            self.net_label.set_text("Connected to the internet.")
            self.welcome_next.set_label("_Next")
        elif ON_STICK:
            self.net_label.set_text("Not connected to the internet. Setup does not need it; your apps "
                                    "download the first time Nova OS is online.")
            self.welcome_next.set_label("_Next")
        else:
            self.net_label.set_text("Not connected to the internet. Press Connect to Wi-Fi.")
            self.welcome_next.set_label("_Connect to Wi-Fi")
        self.welcome_next.set_use_underline(True)
        if self.stack.get_visible_child_name() == "welcome":
            say(self.net_label.get_text())
        if ok and self.stack.get_visible_child_name() == "wifi":
            self.wifi_status.set_text("Connected.")
            say("Connected to the internet.")
            self.go("where")
        return False

    def nmcli(self, *args):
        cmd = ["nmcli", *args] if os.geteuid() == 0 else [SUDO, "-n", "nmcli", *args]
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def build_wifi(self):
        box = self.page("wifi", "Connect to Wi-Fi",
                        "Choose your network, type its password and press Connect. "
                        "A network with a cable plugged in connects by itself.")
        self.wifi_list = Gtk.ListBox()
        self.wifi_list.get_accessible().set_name("Wi-Fi networks")
        # Enter on a network moves to the password box.
        self.wifi_list.connect("row-activated", lambda *_: self.wifi_pw.grab_focus())
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_min_content_height(220)
        scroller.add(self.wifi_list)
        box.pack_start(scroller, True, True, 0)
        box.pack_start(Gtk.Label(label="Wi-Fi password", xalign=0), False, False, 0)
        self.wifi_pw = Gtk.Entry(visibility=False, input_purpose=Gtk.InputPurpose.PASSWORD)
        self.wifi_pw.get_accessible().set_name("Wi-Fi password")
        self.wifi_pw.connect("activate", lambda *_: self.wifi_connect())
        box.pack_start(self.wifi_pw, False, False, 0)
        self.wifi_status = Gtk.Label(label="", xalign=0, wrap=True)
        self.wifi_status.get_style_context().add_class("body")
        box.pack_start(self.wifi_status, False, False, 0)
        refresh = Gtk.Button.new_with_mnemonic("_Look again")
        refresh.connect("clicked", lambda *_: self.wifi_scan())
        box.pack_start(refresh, False, False, 0)
        self.buttons(box, "welcome", "C_onnect", self.wifi_connect)
        box.first_focus = self.wifi_list

    def wifi_scan(self):
        self.wifi_status.set_text("Looking for networks")

        def work():
            r = self.nmcli("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "yes")
            nets = {}
            for line in (r.stdout if r else "").splitlines():
                parts = line.replace("\\:", "\0").split(":")
                if len(parts) < 3 or not parts[0]:
                    continue
                ssid = parts[0].replace("\0", ":")
                signal = int(parts[1]) if parts[1].isdigit() else 0
                if ssid not in nets or nets[ssid][0] < signal:
                    nets[ssid] = (signal, parts[2])
            GLib.idle_add(self.wifi_fill, sorted(nets.items(), key=lambda kv: -kv[1][0]))
        threading.Thread(target=work, daemon=True).start()

    def wifi_fill(self, nets):
        for row in self.wifi_list.get_children():
            self.wifi_list.remove(row)
        for ssid, (signal, security) in nets:
            lock = "" if security in ("", "--") else ", needs a password"
            label = Gtk.Label(label=f"{ssid}  ({signal}% signal{lock})", xalign=0)
            row = Gtk.ListBoxRow()
            row.add(label)
            row.ssid = ssid
            self.wifi_list.add(row)
        self.wifi_list.show_all()
        if nets:
            first = self.wifi_list.get_row_at_index(0)
            self.wifi_list.select_row(first)
            # The list was empty when the page opened, so keyboard focus had moved past it: put it
            # on the strongest network, unless the password is being typed.
            if not self.wifi_pw.has_focus() and self.stack.get_visible_child_name() == "wifi":
                first.grab_focus()
            self.wifi_status.set_text(f"{len(nets)} networks found. The strongest is chosen.")
        else:
            self.wifi_status.set_text("No Wi-Fi networks found. Press Look again.")
        say(self.wifi_status.get_text())
        return False

    def wifi_connect(self):
        row = self.wifi_list.get_selected_row()
        if row is None:
            self.wifi_status.set_text("Choose a network first.")
            say("Choose a network first.")
            return
        ssid, pw = row.ssid, self.wifi_pw.get_text()
        self.wifi_status.set_text(f"Connecting to {ssid}")
        say(f"Connecting to {ssid}")

        def work():
            args = ["device", "wifi", "connect", ssid] + (["password", pw] if pw else [])
            r = self.nmcli(*args)
            ok = r is not None and r.returncode == 0
            GLib.idle_add(self.wifi_done, ssid, ok, (r.stderr or r.stdout).strip() if r else "")
        threading.Thread(target=work, daemon=True).start()

    def wifi_done(self, ssid, ok, message):
        if ok:
            self.wifi_pw.set_text("")
            self.wifi_status.set_text(f"Connected to {ssid}. Checking the internet")
            self.check_online()
        else:
            text = "Wrong password, or the network did not answer. Try again." if message else "Could not connect."
            self.wifi_status.set_text(text)
            say(text)
        return False

    def build_where(self):
        box = self.page("where", "Where to put Nova OS",
                        "Choose where Nova OS goes. A partition Nova OS can reuse comes first and is "
                        "chosen for you. Replacing Windows, or erasing a whole disk, deletes everything on "
                        "it, so choose those only when you mean it. USB drives come last.")
        self.where_list = Gtk.ListBox()
        self.where_list.get_accessible().set_name("Partitions")
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.add(self.where_list)
        box.pack_start(scroller, True, True, 0)
        self.where_empty = Gtk.Label(label="", xalign=0, wrap=True)
        self.where_empty.get_style_context().add_class("warning")
        box.pack_start(self.where_empty, False, False, 0)
        box.first_focus = self.where_list
        self.buttons(box, "welcome", "_Next", self.where_next)

    def fill_where(self):
        for child in self.where_list.get_children():
            self.where_list.remove(child)
        self.found = partitions()
        for d in self.found:
            row = Gtk.ListBoxRow()
            row.part = d
            row.add(Gtk.Label(label=describe(d), xalign=0, margin=8))
            row.get_accessible().set_name(describe(d))
            self.where_list.add(row)
        self.where_list.show_all()
        if self.found:
            self.where_list.select_row(self.where_list.get_row_at_index(0))
            self.where_empty.set_text("")
        else:
            self.where_empty.set_text("No partition or disk can take Nova OS. It needs an ext4 or empty "
                                      "partition, or a disk, of at least 30 GB.")

    def where_next(self):
        row = self.where_list.get_selected_row()
        if row is None:
            say("Choose a partition first.")
            return
        self.choice = row.part
        self.go("password")

    def build_apps(self):
        box = self.page("apps", "Choose your apps",
                        "Tick the apps you want. Space ticks or unticks one. They download with Nova OS, "
                        "so they are ready when Setup finishes.")
        grid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.app_boxes = []
        for app in catalogue():
            check = Gtk.CheckButton(label=f"{app['name']}: {app['description']}")
            check.set_active(app.get("checked", False))
            check.app_id = app["id"]
            check.app_name = app["name"]
            grid.pack_start(check, False, False, 0)
            self.app_boxes.append(check)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_min_content_height(300)
        scroller.add(grid)
        box.pack_start(scroller, True, True, 0)
        if self.app_boxes:
            box.first_focus = self.app_boxes[0]
        self.buttons(box, "where", "_Next", lambda: self.go("password"))

    def chosen_apps(self):
        return [c for c in self.app_boxes if c.get_active()]

    def apps_summary(self):
        names = []
        if not names:
            return "You choose your other apps, like Chrome and Steam, when you first sign in."
        return "These apps download with Nova OS: " + ", ".join(names) + "."

    def build_password(self):
        box = self.page("password", "About you",
                        "Type your name. The user name is filled in from it and the computer is called nova; "
                        "you can change both, here or later in Settings. Then type a password twice. You "
                        "need it to change settings and install updates.")
        grid = Gtk.Grid(row_spacing=6, column_spacing=12)
        self.full_name = Gtk.Entry()
        self.user_name = Gtk.Entry(max_length=32)
        self.host_name = Gtk.Entry(max_length=63, text="nova")
        self.pw1 = Gtk.Entry(visibility=False)
        self.pw2 = Gtk.Entry(visibility=False, activates_default=False)
        rows = (("Your name", self.full_name), ("User name", self.user_name),
                ("Computer name", self.host_name), ("Password", self.pw1), ("Password again", self.pw2))
        for i, (label, entry) in enumerate(rows):
            entry.get_accessible().set_name(label)
            entry.set_hexpand(True)
            grid.attach(Gtk.Label(label=label, xalign=0), 0, i, 1, 1)
            grid.attach(entry, 1, i, 1, 1)
        for i, (_, entry) in enumerate(rows[:-1]):
            entry.connect("activate", lambda _e, nxt=rows[i + 1][1]: nxt.grab_focus())
        self.pw2.connect("activate", lambda *_: self.password_next())
        box.pack_start(grid, False, False, 0)
        # The user name follows the name until it is typed in by hand.
        self.user_name_typed = False
        self.full_name.connect("changed", self.name_changed)
        self.user_name.connect("changed", lambda e: setattr(self, "user_name_typed", e.has_focus()))
        self.pw_error = Gtk.Label(label="", xalign=0, wrap=True)
        self.pw_error.get_style_context().add_class("warning")
        box.pack_start(self.pw_error, False, False, 0)
        box.first_focus = self.full_name
        self.buttons(box, "where", "_Next", self.password_next)

    def name_changed(self, entry):
        if self.user_name_typed:
            return
        first = (entry.get_text().strip().split() or [""])[0].lower()
        suggestion = re.sub(r"[^a-z0-9_-]", "", first).lstrip("0123456789-")[:32]
        self.user_name.set_text(suggestion)

    def password_next(self):
        full = self.full_name.get_text().strip()
        user = self.user_name.get_text().strip()
        host = self.host_name.get_text().strip()
        a, b = self.pw1.get_text(), self.pw2.get_text()
        focus, problem = None, ""
        if not full or any(c in full for c in ":,\n"):
            focus, problem = self.full_name, "Type your name, without colons or commas."
        elif not USER_RE.fullmatch(user) or user in RESERVED_USERS:
            focus, problem = self.user_name, ("The user name must start with a small letter and use only small "
                                              "letters, numbers, dashes and underscores, up to 32 characters.")
        elif not HOST_RE.fullmatch(host):
            focus, problem = self.host_name, ("The computer name may use letters, numbers and dashes, "
                                              "up to 63 characters, and cannot start or end with a dash.")
        elif not a:
            focus, problem = self.pw1, "Type a password."
        elif a != b:
            focus, problem = self.pw1, "The two passwords are different."
        elif ":" in a or "\n" in a:
            focus, problem = self.pw1, "The password cannot contain a colon or a new line."
        self.pw_error.set_text(problem)
        if problem:
            say(problem)
            focus.grab_focus()
            return
        self.go("confirm")

    def build_confirm(self):
        box = self.page("confirm", "Ready to install", "")
        self.confirm_text = box.get_children()[1]
        self.buttons(box, "password", "_Erase and install", self.start, destructive=True)

    def build_installing(self):
        box = self.page("installing", "Installing Nova OS", "Do not turn the computer off or remove the USB stick.")
        self.status = Gtk.Label(label="Starting", xalign=0, wrap=True)
        self.status.get_style_context().add_class("body")
        box.pack_start(self.status, False, False, 0)
        self.bar = Gtk.ProgressBar(show_text=True)
        self.bar.get_accessible().set_name("Install progress")
        box.pack_start(self.bar, False, False, 0)
        self.restart = self.buttons(box, None, "_Restart now", self.reboot)
        self.restart.set_sensitive(False)
        box.first_focus = self.bar
        self.bar.set_can_focus(True)

    # --- installing --------------------------------------------------------------------------
    def start(self):
        self.go("installing")
        password = self.pw1.get_text()
        self.pw1.set_text("")
        self.pw2.set_text("")
        # Only the Nova apps (core) install from the stick. The rest (Chrome, Steam, Discord...) are
        # ticked by the owner in Choose your apps at the first sign-in: Setup had no page to untick
        # them, so every pre-ticked app downloaded during the install and made it far longer.
        apps = ""
        who = (self.user_name.get_text().strip(), self.full_name.get_text().strip(), self.host_name.get_text().strip())
        threading.Thread(target=self.run_install, args=(self.choice["path"], password, apps, who), daemon=True).start()

    def run_install(self, part, password, apps, who):
        args = [part] + (["--replace-windows"] if self.choice.get("windows") else [])
        cmd = [INSTALLER, *args] if os.geteuid() == 0 else [SUDO, "-n", INSTALLER, *args]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        proc.stdin.write("\n".join([password, apps, *who]) + "\n")
        proc.stdin.close()
        error = None
        for line in proc.stdout:
            line = line.rstrip("\n")
            print(line, flush=True)
            if line.startswith("STEP "):
                count, _, text = line[5:].partition(" ")
                n, total = (int(x) for x in count.split("/"))
                GLib.idle_add(self.progress, n, total, text)
            elif line.startswith("ERROR "):
                error = line[6:]
        code = proc.wait()
        GLib.idle_add(self.finished, code == 0 and error is None, error or f"Setup stopped (code {code}).")

    def progress(self, n, total, text):
        self.status.set_text(text)
        self.bar.set_fraction((n - 1) / total)
        self.bar.set_text(f"Step {n} of {total}")
        say(text)
        return False

    def finished(self, ok, error):
        # Save the log now, with the whole install in it, to the Shared partition (D: in Windows).
        subprocess.Popen([SUDO, "-n", "nova-stick-log"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ok:
            self.bar.set_fraction(1.0)
            self.bar.set_text("Done")
            self.status.set_text("Nova OS is installed. Remove the USB stick, then press Restart now.")
            self.restart.set_sensitive(True)
            self.restart.grab_focus()
            say("Nova OS is installed. Remove the USB stick, then press Enter to restart.")
        else:
            self.status.set_text(f"Setup could not finish: {error}")
            self.bar.set_text("Stopped")
            # Back to the password page to try again (the password is not kept).
            self.failed = True
            self.restart.set_label("_Try again")
            self.restart.set_sensitive(True)
            self.restart.grab_focus()
            say(f"Setup could not finish. {error}. Press Enter to try again.")
        return False

    def reboot(self):
        if getattr(self, "failed", False):
            self.failed = False
            self.restart.set_label("_Restart now")
            self.restart.set_sensitive(False)
            self.bar.set_fraction(0.0)
            self.bar.set_text("")
            self.go("password")
            return
        subprocess.Popen(["systemctl", "reboot"])


def main():
    if os.environ.get("NOVA_SETUP_TEST") == "list":
        for d in partitions():
            print(describe(d))
        return 0
    if os.environ.get("NOVA_SETUP_TEST") == "apps":
        for app in catalogue():
            print(f"{app['id']}\t{app['name']}\t{'on' if app.get('checked') else 'off'}")
        return 0
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    Setup()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
