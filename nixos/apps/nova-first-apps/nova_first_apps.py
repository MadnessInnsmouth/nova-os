#!/usr/bin/env python3
"""Choose your apps: opens at the first sign-in after Nova OS Setup, like Nova OS's first setup.

Lists the apps from apps-catalogue.nix that are not Nova's own (Nova's apps come with Nova OS),
with the usual ones ticked. Install hands the list to nova-os-apps-change, which asks for the
password and downloads them in the background; Nova OS says when they are ready.
Not now closes it for good: Settings, Apps adds or removes apps any time.
  nova-first-apps          open the window
  nova-first-apps --first  the sign-in autostart: only when it has not been answered yet
"""
import json
import os
import subprocess
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

CATALOGUE = os.environ.get("NOVA_APPS_CATALOGUE", "")
DONE = os.path.join(GLib.get_user_config_dir(), "nova-os", "first-apps.done")


def say(text):
    subprocess.Popen(["linda-speak", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def mark_done():
    os.makedirs(os.path.dirname(DONE), exist_ok=True)
    open(DONE, "w").close()


def catalogue():
    try:
        with open(CATALOGUE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


class FirstApps(Gtk.Window):
    def __init__(self, apps):
        super().__init__(title="Choose your apps")
        self.set_default_size(620, 560)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", Gtk.main_quit)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)
        self.add(box)
        title = Gtk.Label(xalign=0)
        title.set_markup("<span size='x-large' weight='bold'>Choose your apps</span>")
        box.pack_start(title, False, False, 0)
        intro = Gtk.Label(xalign=0, wrap=True, label=(
            "Nova OS and its own apps are ready. Tick the other apps you want, then press Install. "
            "They download in the background and Nova OS says when they are ready. "
            "Settings, Apps adds or removes apps any time."))
        box.pack_start(intro, False, False, 0)
        listbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.checks = []
        for app in apps:
            check = Gtk.CheckButton(label=f"{app['name']}: {app['description']}")
            check.set_active(False)  # nothing is pre-ticked: the owner ticks what they want
            check.app_id = app["id"]
            listbox.pack_start(check, False, False, 0)
            self.checks.append(check)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.add(listbox)
        box.pack_start(scroller, True, True, 0)
        self.status = Gtk.Label(xalign=0, wrap=True)
        box.pack_start(self.status, False, False, 0)
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        later = Gtk.Button.new_with_mnemonic("_Not now")
        later.connect("clicked", self.not_now)
        self.install = Gtk.Button.new_with_mnemonic("_Install")
        self.install.connect("clicked", self.on_install)
        buttons.pack_start(later, False, False, 0)
        buttons.pack_start(self.install, False, False, 0)
        box.pack_start(buttons, False, False, 0)
        self.show_all()
        (self.checks[0] if self.checks else self.install).grab_focus()
        say("Choose your apps. Tick the apps you want, then press Install.")

    def not_now(self, _button):
        mark_done()
        say("No apps added. Settings, Apps adds them any time.")
        self.destroy()

    def on_install(self, _button):
        wanted = [c.app_id for c in self.checks if c.get_active()]
        if not wanted:
            self.not_now(None)
            return
        self.install.set_sensitive(False)
        self.status.set_text("Asking for your password")
        # pkexec asks for the password; the download itself runs as a system service.
        proc = subprocess.run(["nova-os-apps-change", "set", ",".join(wanted)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if proc.returncode != 0:
            self.install.set_sensitive(True)
            self.status.set_text("The apps were not installed. Press Install to try again.")
            say("The apps were not installed. Press Install to try again.")
            return
        mark_done()
        # The download service itself says when the apps are ready, or that they could not be installed.
        say("Downloading your apps. Nova OS says when they are ready.")
        self.destroy()


def main():
    if "--first" in sys.argv and os.path.exists(DONE):
        return 0
    apps = catalogue()
    if not apps:
        return 0
    FirstApps(apps)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
