#!/usr/bin/env python3
"""Nova OS Settings: the one settings app, laid out like Windows Settings.

A category list on the left, the chosen category's settings on the right, as in Windows 11.
Up and Down move through the categories and show each one at once; Linda reads its name.
Tab (or Enter) moves into the settings on the right; Shift+Tab from the first setting, Escape or
Alt+Left goes back to the list, on the same category.
Every control has the name Linda reads. Moved from Nova OS (GNOME) to MATE: the switches change
MATE's own settings, and the buttons open MATE's settings windows.

    nova-settings [category]     open on a category: system, devices, streamdeck, network,
                                 personalisation, apps, nova, accounts, time, gaming, accessibility, privacy
                                 (sound and power open System)
"""
import json
import os
import subprocess
import sys
import threading
import time

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("Atk", "1.0")
    from gi.repository import Atk, Gdk, Gio, GLib, Gtk
except (ImportError, ValueError) as error:
    print(f"Nova OS Settings needs PyGObject and GTK 3: {error}", file=sys.stderr)
    raise SystemExit(1)

HELPER = "novaos-settings-helper"
CATALOGUE = os.environ.get("NOVA_APPS_CATALOGUE", "")
DARK_THEME = "NovaOS"
LIGHT_THEME = "Yaru"
CONTRAST_THEME = "HighContrast"

# What "Make Nova OS apps the defaults" sets: your own apps wherever they can open a file.
DEFAULT_APPS = {
    "caja-folder-handler.desktop": ["inode/directory"],
    "novaplayer.desktop": [
        "audio/mpeg", "audio/mp4", "audio/x-m4a", "audio/aac", "audio/ogg", "audio/opus", "audio/flac",
        "audio/x-flac", "audio/wav", "audio/x-wav", "audio/webm", "audio/x-ms-wma", "video/mp4",
        "video/mpeg", "video/webm", "video/x-matroska", "video/quicktime", "video/x-msvideo", "video/ogg",
        "video/x-ms-wmv", "video/3gpp",
    ],
}


# --- small helpers -----------------------------------------------------------------------------
def run(*args):
    try:
        return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=7200).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def output(*args, timeout=20):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def spawn(*args):
    try:
        subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def gget(schema, key):
    return output("gsettings", "get", schema, key)


def get_bool(schema, key, default=False):
    value = gget(schema, key)
    return value == "true" if value in ("true", "false") else default


def set_bool(schema, key, value):
    run("gsettings", "set", schema, key, "true" if value else "false")


def say(text):
    run("linda-speak", text)
    return False


def name(widget, text):
    """Give a control the accessible name Linda reads."""
    accessible = widget.get_accessible()
    if accessible is not None:
        accessible.set_name(text)
    return widget


def label_for(label, widget):
    """Ties a visible label to its control: Alt plus its underlined letter reaches it, and Linda reads
    the label as the control's name (the AT-SPI labelled-by relation)."""
    label.set_mnemonic_widget(widget)
    mine, theirs = label.get_accessible(), widget.get_accessible()
    if mine is not None and theirs is not None:
        theirs.add_relationship(Atk.RelationType.LABELLED_BY, mine)
        mine.add_relationship(Atk.RelationType.LABEL_FOR, theirs)
    return widget


def describe(widget, text):
    # A hover tip only: Linda reads an accessible description after every name, which made each
    # page far too wordy. The name says what the control is; that is enough.
    widget.set_tooltip_text(text)


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def charge_threshold_files():
    base = "/sys/class/power_supply"
    try:
        return [os.path.join(base, d, "charge_control_end_threshold") for d in sorted(os.listdir(base))
                if os.path.exists(os.path.join(base, d, "charge_control_end_threshold"))]
    except OSError:
        return []


def battery_health():
    """Lines for Battery health: how much the battery holds now against when it was new."""
    base = "/sys/class/power_supply"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    for d in names:
        b = os.path.join(base, d)
        if read(os.path.join(b, "type")) != "Battery":
            continue
        lines = []
        for now_f, new_f, unit, scale in (("energy_full", "energy_full_design", "watt-hours", 1e6),
                                          ("charge_full", "charge_full_design", "amp-hours", 1e6)):
            now, new = read(os.path.join(b, now_f)), read(os.path.join(b, new_f))
            if now.isdigit() and new.isdigit() and int(new) > 0:
                health = round(100 * int(now) / int(new))
                word = ("good" if health >= 80 else "worn: it runs down faster than when new" if health >= 60
                        else "very worn: think about a new battery")
                lines.append(f"Battery health {health} percent, {word}.")
                lines.append(f"Holds {int(now) / scale:.1f} {unit} when full; {int(new) / scale:.1f} when new.")
                break
        cycles = read(os.path.join(b, "cycle_count"))
        if cycles.isdigit() and int(cycles) > 0:
            lines.append(f"Charged {cycles} times (full charge cycles).")
        tech, maker = read(os.path.join(b, "technology")), read(os.path.join(b, "manufacturer"))
        if tech or maker:
            lines.append("Battery: " + " ".join(x for x in (maker, tech) if x) + ".")
        return lines or ["This battery does not report its health."]
    return []


def battery_summary():
    base = "/sys/class/power_supply"
    try:
        for d in sorted(os.listdir(base)):
            if read(os.path.join(base, d, "type")) == "Battery":
                level = read(os.path.join(base, d, "capacity"), "?")
                status = read(os.path.join(base, d, "status"), "").lower()
                return f"Battery {level} percent, {status}." if status else f"Battery {level} percent."
    except OSError:
        pass
    return "No battery found: this PC runs on mains power."


def sinks():
    """Sound outputs as (name, description), and the default's name."""
    try:
        data = json.loads(output("pactl", "-f", "json", "list", "sinks") or "[]")
    except json.JSONDecodeError:
        data = []
    default = output("pactl", "get-default-sink")
    return [(s.get("name", ""), s.get("description") or s.get("name", "")) for s in data], default


# --- a page of controls ------------------------------------------------------------------------
class Page(Gtk.Box):
    def __init__(self, window, title, intro=""):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.title = title
        self.first = None
        self.set_border_width(28)
        heading = Gtk.Label(xalign=0)
        heading.set_markup(f"<span size='xx-large' weight='bold'>{GLib.markup_escape_text(title)}</span>")
        accessible = heading.get_accessible()
        if accessible is not None:
            accessible.set_role(Atk.Role.HEADING)
        self.pack_start(heading, False, False, 0)
        # Controls go into the page until the first section, then into that section's group.
        self.target = self
        # Intros are no longer shown: Linda read them out in full on every page.

    def _remember(self, widget):
        if self.first is None:
            self.first = widget
        return widget

    def put(self, widget):
        self.target.pack_start(widget, False, False, 0)
        return widget

    def section(self, text):
        """Starts a group of controls. Linda says its name ("Sound, grouping") as Tab moves into it,
        as NVDA says a Windows group box."""
        group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        group.set_margin_top(10)
        accessible = group.get_accessible()
        if accessible is not None:
            accessible.set_role(Atk.Role.GROUPING)
            accessible.set_name(text)
        label = Gtk.Label(xalign=0)
        label.set_markup(f"<b>{GLib.markup_escape_text(text)}</b>")
        group.pack_start(label, False, False, 0)
        self.pack_start(group, False, False, 0)
        self.target = group

    def note(self, text):
        """A line of information. Tab reaches it, so Linda reads it like the rest of the page."""
        label = Gtk.Label(label=text, xalign=0)
        label.set_line_wrap(True)
        label.set_can_focus(True)
        self.put(label)
        return label

    def switch(self, label, active, on_change, description=""):
        row = Gtk.Box(spacing=12)
        caption = Gtk.Label(label=label, xalign=0)
        row.pack_start(caption, True, True, 0)
        toggle = name(Gtk.Switch(valign=Gtk.Align.CENTER), label)
        if description:
            describe(toggle, description)
        label_for(caption, toggle)
        toggle.set_active(active)
        # Returning False lets the switch show its new state.
        toggle.connect("state-set", lambda _w, state: (on_change(state), False)[1])
        row.pack_end(toggle, False, False, 0)
        self.put(row)
        return self._remember(toggle)

    def button(self, label, on_click, description=""):
        button = name(Gtk.Button(label=label, halign=Gtk.Align.START), label)
        if description:
            describe(button, description)
        button.connect("clicked", lambda _w: on_click())
        self.put(button)
        return self._remember(button)

    def choice(self, label, options, current, on_change):
        """A combo box of (value, text) options, read as NVDA reads one on Windows: "Power mode, combo
        box, Balanced". Up and Down (also Home, End, Page Up and Page Down) change it at once and Linda
        says the new choice; Alt+Down or Space opens the list.

        The combo box gets no accessible name of its own: GTK 3 names it by its current choice, which
        Linda reads as its value and says again on every change (a name set here hid the value and
        silenced the changes). Its name is the label tied to it."""
        row = Gtk.Box(spacing=12)
        caption = Gtk.Label(label=label, xalign=0)
        row.pack_start(caption, True, True, 0)
        combo = Gtk.ComboBoxText()
        combo.set_tooltip_text(label)
        for value, text in options:
            combo.append(str(value), text)
        if not combo.set_active_id(str(current)):
            combo.set_active(0)
        label_for(caption, combo)
        combo.connect("changed", lambda c: on_change(c.get_active_id()))
        row.pack_end(combo, False, False, 0)
        self.put(row)
        return self._remember(combo)

    def slider(self, label, value, on_change):
        row = Gtk.Box(spacing=12)
        caption = Gtk.Label(label=label, xalign=0)
        row.pack_start(caption, False, False, 0)
        scale = name(Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5), label)
        scale.set_value(value)
        scale.set_hexpand(True)
        label_for(caption, scale)
        scale.connect("value-changed", lambda s: on_change(int(s.get_value())))
        row.pack_start(scale, True, True, 0)
        self.put(row)
        return self._remember(scale)


# --- the window --------------------------------------------------------------------------------
class Settings(Gtk.Window):
    CATEGORIES = [
        ("system", "System", "Sound, display, notifications, power and battery, storage"),
        ("devices", "Bluetooth & devices", "Bluetooth, mouse and touchpad, printers"),
        ("streamdeck", "Stream deck & touchpad", "Touchpad, swipes, and laptop keys as a stream deck"),
        ("network", "Network & internet", "Wi-Fi, airplane mode, Ethernet and VPN"),
        ("personalisation", "Personalisation", "Dark mode, background, animations"),
        ("apps", "Apps", "Add or remove apps, default apps, apps that start at sign-in"),
        ("nova", "Nova apps", "Nova Search, Nova, Nova Overlay, Nova Drop and the sound tools"),
        ("accounts", "Accounts", "Your account and password"),
        ("time", "Time & language", "Date and time, keyboard and shortcuts"),
        ("gaming", "Gaming", "Game mode and Steam"),
        ("accessibility", "Accessibility", "Linda screen reader, activity log, contrast, text size, keys"),
        ("privacy", "Privacy & security", "Screen lock, camera and microphone"),
    ]
    ALIASES = {"sound": "system", "power": "system", "reader": "accessibility", "defaults": "apps",
               "desktop": "personalisation", "linda": "accessibility",
               "deck": "streamdeck", "stream-deck": "streamdeck", "touchpad": "streamdeck",
               "trackpad": "streamdeck", "gestures": "streamdeck", "search": "nova"}

    ICONS = {
        "system": "computer", "devices": "bluetooth", "streamdeck": "input-touchpad",
        "network": "network-wireless", "personalisation": "preferences-desktop-wallpaper",
        "apps": "applications-other", "nova": "starred", "accounts": "avatar-default",
        "time": "preferences-system-time", "gaming": "applications-games",
        "accessibility": "preferences-desktop-accessibility", "privacy": "security-high",
    }
    # Windows 11 look: rounded rows, the chosen one tinted with a bar of the accent colour on its left.
    CSS = b"""
    .nova-sidebar { padding: 12px 8px; }
    .nova-sidebar list, .nova-sidebar row { background: transparent; }
    .nova-sidebar row { border-radius: 6px; padding: 9px 12px; margin: 1px 0; }
    .nova-sidebar row:hover { background-color: alpha(@theme_fg_color, 0.06); }
    .nova-sidebar row:selected { background-color: alpha(@theme_selected_bg_color, 0.30);
                                 color: @theme_fg_color; box-shadow: inset 3px 0 @theme_selected_bg_color; }
    .nova-app-title { padding: 4px 12px 12px 12px; }
    """

    def __init__(self, start=""):
        super().__init__(title="Settings")
        self.set_default_size(1020, 680)
        self.set_icon_name("preferences-system")
        self.current = None
        self.pages = {}
        self.pending = 0
        css = Gtk.CssProvider()
        css.load_from_data(self.CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        body = Gtk.Box()
        body.pack_start(self.sidebar(), False, False, 0)
        body.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True)
        body.pack_start(self.stack, True, True, 0)
        self.add(body)
        self.connect("key-press-event", self.on_key)
        start = self.ALIASES.get(start, start)
        keys = [key for key, _t, _d in self.CATEGORIES]
        chosen = start if start in keys else keys[0]
        self.listbox.select_row(self.row_for(chosen))
        self.show_category(chosen)
        # Opened on a category (nova-settings network): straight into its settings. Otherwise the list.
        GLib.idle_add(self.focus_panel if start in keys else self.focus_sidebar)

    # The category list on the left, as Windows 11 Settings shows it.
    def sidebar(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_size_request(280, -1)
        box.get_style_context().add_class("nova-sidebar")
        heading = Gtk.Label(xalign=0)
        heading.set_markup("<span size='x-large' weight='bold'>Settings</span>")
        heading.get_style_context().add_class("nova-app-title")
        box.pack_start(heading, False, False, 0)
        self.listbox = name(Gtk.ListBox(), "Settings categories")
        # BROWSE: Up and Down move the selection itself, so the page on the right follows the arrows.
        self.listbox.set_selection_mode(Gtk.SelectionMode.BROWSE)
        for key, title, description in self.CATEGORIES:
            row = Gtk.ListBoxRow()
            row.key = key
            inner = Gtk.Box(spacing=14)
            icon = Gtk.Image.new_from_icon_name(self.ICONS.get(key, "preferences-system"), Gtk.IconSize.LARGE_TOOLBAR)
            inner.pack_start(icon, False, False, 0)
            inner.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
            row.add(inner)
            name(row, title)
            describe(row, description)
            row.set_tooltip_text(description)
            self.listbox.add(row)
        self.listbox.connect("row-selected", self.on_row_selected)
        self.listbox.connect("row-activated", lambda _l, row: self.focus_panel())
        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.add(self.listbox)
        box.pack_start(scroller, True, True, 0)
        return box

    def row_for(self, key):
        for row in self.listbox.get_children():
            if getattr(row, "key", None) == key:
                return row
        return None

    def on_row_selected(self, _listbox, row):
        """The page follows the selection 120 ms later, so holding Down does not build every page
        on the way (some pages ask the system for their values when first shown)."""
        if row is None:
            return
        if self.pending:
            GLib.source_remove(self.pending)

        def show():
            self.pending = 0
            self.show_category(row.key)
            return False
        self.pending = GLib.timeout_add(120, show)

    def show_category(self, key):
        if key not in self.pages:
            page = getattr(self, f"page_{key}")()
            scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
            scroller.add(page)
            scroller.show_all()
            self.stack.add_named(scroller, key)
            self.pages[key] = page
        page = self.pages[key]
        self.stack.set_visible_child_name(key)
        self.set_title(f"Settings - {page.title}")
        self.current = key
        return False

    def open_category(self, key):
        """Chooses a category in the list and moves into its settings."""
        row = self.row_for(key)
        if row is not None:
            self.listbox.select_row(row)
        self.show_category(key)
        self.focus_panel()
        return False

    def focus_panel(self):
        # A page still waiting on its 120 ms pause is shown now, so Tab never lands on the old one.
        if self.pending:
            GLib.source_remove(self.pending)
            self.pending = 0
            row = self.listbox.get_selected_row()
            if row is not None:
                self.show_category(row.key)
        page = self.pages.get(self.current)
        if page is None:
            return False
        if page.first is not None:
            page.first.grab_focus()
        else:
            page.child_focus(Gtk.DirectionType.TAB_FORWARD)
        return False

    def focus_sidebar(self):
        row = self.row_for(self.current) or self.listbox.get_row_at_index(0)
        if row is not None:
            self.listbox.select_row(row)
            row.grab_focus()
        return False

    def in_sidebar(self):
        widget = self.get_focus()
        return widget is not None and (widget is self.listbox or widget.is_ancestor(self.listbox))

    def on_key(self, _w, event):
        alt = event.state & Gdk.ModifierType.MOD1_MASK
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        key = event.keyval
        if self.in_sidebar():
            # Tab goes to the settings on the right (GTK would stop on the scroll bar first).
            if key == Gdk.KEY_Tab and not ctrl:
                self.focus_panel()
                return True
            return False
        if key == Gdk.KEY_Escape or (key == Gdk.KEY_Left and alt):
            self.focus_sidebar()
            return True
        page = self.pages.get(self.current)
        if key == Gdk.KEY_ISO_Left_Tab and page is not None and self.get_focus() is page.first:
            self.focus_sidebar()
            return True
        return False

    def root(self, *args, done="", failed=""):
        """Runs novaos-settings-helper as root in the background and says how it went."""
        def work():
            ok = run("pkexec", HELPER, *args)
            message = done if ok else failed
            if message:
                GLib.idle_add(say, message)
        threading.Thread(target=work, daemon=True).start()

    # --- System --------------------------------------------------------------------------------
    def page_system(self):
        p = Page(self, "System")
        p.section("Sound")
        outputs, default = sinks()
        if outputs:
            p.choice("Sound output", outputs, default, lambda v: v and run("pactl", "set-default-sink", v))
        volume = output("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@").split()
        try:
            level = int(float(volume[1]) * 100)
        except (IndexError, ValueError):
            level = 50
        p.slider("Volume", level, lambda v: run("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{v}%"))
        p.button("Audio centre", lambda: spawn("nova-audio"), "Microphone, each app's volume, Louder")
        p.button("Soundboard", lambda: spawn("nova-soundboard"))
        p.button("Soundboard popup (Ctrl+Win+S)", lambda: spawn("nova-soundpad"))
        p.section("Display")
        try:
            bright = int(output("nova-brightness", "get") or 100)
        except ValueError:
            bright = 100
        p.slider("Brightness (below 10 dims past the screen's lowest)", bright,
                 lambda v: spawn("nova-brightness", "set", str(v)))

        p.section("Display")
        p.button("Display settings", lambda: spawn("mate-display-properties"),
                 "Resolution, scale, screens and refresh rate")
        screen_off = [(0, "Never"), (60, "1 minute"), (300, "5 minutes"), (600, "10 minutes"),
                      (900, "15 minutes"), (1800, "30 minutes")]
        p.choice("Turn off the screen after, plugged in", screen_off,
                 gget("org.mate.power-manager", "sleep-display-ac"),
                 lambda v: run("gsettings", "set", "org.mate.power-manager", "sleep-display-ac", v))
        p.choice("Turn off the screen after, on battery", screen_off,
                 gget("org.mate.power-manager", "sleep-display-battery"),
                 lambda v: run("gsettings", "set", "org.mate.power-manager", "sleep-display-battery", v))

        p.section("Start-up sound")
        current = "off" if os.path.exists("/etc/novaos/startup-sound-off") else (read("/etc/novaos/startup-sound") or "clip")
        p.choice("Start-up sound", [("clip", "Soundboard clip"), ("soft", "Soft"), ("dawn", "Dawn"),
                                    ("droplet", "Droplet"), ("glow", "Glow"), ("breeze", "Breeze"),
                                    ("custom", "Your own sound"), ("off", "Off")],
                 current, self.set_startup_sound)
        p.button("Play the start-up sound", lambda: spawn("novaos-startup-sound", "--preview"))
        p.button("Use your own sound file...", self.choose_startup_sound, "Any sound file up to 10 MB")

        p.section("Notifications")
        p.switch("Do not disturb", get_bool("org.mate.NotificationDaemon", "do-not-disturb"),
                 lambda on: set_bool("org.mate.NotificationDaemon", "do-not-disturb", on))

        p.section("Power & battery")
        p.note(battery_summary())
        profile = output("powerprofilesctl", "get") or "balanced"
        p.choice("Power mode", [("power-saver", "Best battery life"), ("balanced", "Balanced"),
                                ("performance", "Best performance")], profile,
                 lambda v: run("powerprofilesctl", "set", v))
        p.switch("Switch power mode with the charger", not os.path.exists("/etc/novaos/power-auto-off"),
                 lambda on: self.root("power-auto", "on" if on else "off"),
                 "Plugged in: best performance. On battery: best battery life")
        health = battery_health()
        if health:
            p.section("Battery health")
            for line in health:
                p.note(line)
        if charge_threshold_files():
            p.note("A charge limit keeps the battery healthy longer: lithium batteries wear fastest "
                   "when kept full. Use 80 percent if the laptop is mostly plugged in.")
            saved = read("/etc/novaos/charge-limit") or read(charge_threshold_files()[0], "100")
            p.choice("Battery charge limit", [(100, "Off, charge to 100 percent"), (90, "90 percent"),
                                              (80, "80 percent, best for battery life"),
                                              (60, "60 percent, for always plugged in")],
                     saved, lambda v: v and self.root(
                         "charge-limit", v,
                         done="Charge limit off" if v == "100" else f"Charging stops at {v} percent",
                         failed="The charge limit could not be changed"))
        else:
            p.note("Battery charge limit: this PC's battery does not offer one.")
        p.button("More power settings", lambda: spawn("mate-power-preferences"))

        p.section("Nova OS Update")
        p.note(output("cat", "/var/lib/nova-os/update-commit") and
               f"Installed update {output('cat', '/var/lib/nova-os/update-commit')[:7]}." or
               "Updates download once a day while the charger is plugged in.")
        p.button("Check for updates and install", lambda: spawn(
            "mate-terminal", "--title=Nova OS Update", "--", "sh", "-c",
            "nova-update; echo; printf 'Press Enter to close. '; read x"),
            "Asks for your password, then shows each step")
        p.button("Install the newest update anyway (untested)", lambda: spawn(
            "mate-terminal", "--title=Nova OS Update, untested", "--", "sh", "-c",
            "echo 'This installs the newest Nova OS before its tests have passed. It can break things.'; "
            "echo 'If it does, restart and pick the older Nova OS in the start menu.'; "
            "printf 'Type yes and press Enter to install, or just press Enter to stop: '; read a; "
            "[ \"$a\" = yes ] && nova-update --untested || echo 'Nothing installed.'; "
            "echo; printf 'Press Enter to close. '; read x"),
            "For people who are confident: the newest work, before the tests pass")
        p.section("Storage and about")
        p.button("Storage", lambda: spawn("mate-disk-usage-analyzer"), "Disk Usage Analyzer: what fills your drive")
        p.button("About this PC", lambda: spawn("about-your-device"))
        p.button("Make a problem report", lambda: spawn("novaos-diagnose"))
        return p

    def set_startup_sound(self, value):
        def work():
            ok = bool(value) and run("pkexec", HELPER, "startup-sound", value)
            if ok and value != "off":
                spawn("novaos-startup-sound", "--preview")
            elif not ok:
                GLib.idle_add(say, "The start-up sound could not be changed")
        threading.Thread(target=work, daemon=True).start()

    def choose_startup_sound(self):
        dialog = Gtk.FileChooserNative.new("Choose a start-up sound", self, Gtk.FileChooserAction.OPEN, "Use", "Cancel")
        sounds = Gtk.FileFilter()
        sounds.set_name("Sounds")
        sounds.add_mime_type("audio/*")
        dialog.add_filter(sounds)
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            path = dialog.get_filename()

            def work():
                if run("pkexec", HELPER, "startup-sound-custom", path):
                    spawn("novaos-startup-sound", "--preview")
                else:
                    GLib.idle_add(say, "That sound could not be used. Choose a sound file up to 10 megabytes.")
            threading.Thread(target=work, daemon=True).start()
        dialog.destroy()

    # --- Bluetooth & devices ------------------------------------------------------------------
    def page_devices(self):
        p = Page(self, "Bluetooth & devices")
        powered = "Powered: yes" in output("bluetoothctl", "show", timeout=5)
        p.switch("Bluetooth", powered, lambda on: run("bluetoothctl", "power", "on" if on else "off"))
        p.button("Add or remove Bluetooth devices", lambda: spawn("blueman-manager"))
        p.section("Mouse and touchpad")
        p.button("Touchpad, swipes and stream deck", lambda: self.open_category("streamdeck"))
        p.button("More mouse and touchpad settings", lambda: spawn("mate-mouse-properties"))
        p.section("Other devices")
        p.button("Printers", lambda: spawn("system-config-printer"))
        p.button("Keyboard", lambda: spawn("mate-keyboard-properties"))
        p.section("AirPlay")
        p.note("Shows an iPhone, iPad or Mac screen here, full screen: on the iPhone, Control "
               "Centre, Screen Mirroring, Nova. Music and videos can play here the same way.")
        airplay_off = os.path.expanduser("~/.config/nova-os/airplay.off")

        def set_airplay(v):
            if v:
                if os.path.exists(airplay_off):
                    os.remove(airplay_off)
            else:
                os.makedirs(os.path.dirname(airplay_off), exist_ok=True)
                open(airplay_off, "w").close()
            run("systemctl", "--user", "start" if v else "stop", "airplay-receiver.service")
        p.switch("Show iPhone and Mac screens here (AirPlay)", not os.path.exists(airplay_off),
                 set_airplay, "The laptop appears as Nova in the iPhone's Screen Mirroring.")
        p.section("Function keys")
        p.note("Give F1 to F12 their own job. Off leaves the key to the app you are in.")
        actions = [tuple(line.split("|", 1)) for line in output("novaos-fkeys", "actions").splitlines()
                   if "|" in line]
        for key in output("novaos-fkeys", "keys").split():
            p.choice(key, actions or [("off", "Off")], output("novaos-fkeys", "get", key) or "off",
                     lambda value, key=key: run("novaos-fkeys", "set", key, value))
        return p

    # --- Network --------------------------------------------------------------------------------
    def page_network(self):
        p = Page(self, "Network & internet")
        active = output("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active")
        names = [line.split(":")[0] for line in active.splitlines() if "loopback" not in line]
        p.note("Connected to: " + (", ".join(names) if names else "nothing") + ".")
        p.switch("Wi-Fi", output("nmcli", "radio", "wifi") == "enabled",
                 lambda on: run("nmcli", "radio", "wifi", "on" if on else "off"))
        p.switch("Airplane mode", output("nmcli", "radio", "wifi") == "disabled" and output("nmcli", "radio", "wwan") != "enabled",
                 lambda on: run("nmcli", "radio", "all", "off" if on else "on"))
        p.button("Connect to a Wi-Fi network", lambda: spawn("nova-wifi"), "Find a network and type its password")
        p.button("Saved networks, Ethernet and VPN", lambda: spawn("nm-connection-editor"))
        return p

    # --- Personalisation ----------------------------------------------------------------------
    def page_personalisation(self):
        p = Page(self, "Personalisation")
        theme = gget("org.mate.interface", "gtk-theme").strip("'")
        p.switch("Dark mode", theme == DARK_THEME,
                 lambda on: run("gsettings", "set", "org.mate.interface", "gtk-theme", DARK_THEME if on else LIGHT_THEME))
        p.switch("Animations", get_bool("org.mate.interface", "enable-animations", True),
                 lambda on: set_bool("org.mate.interface", "enable-animations", on))
        p.button("Background, theme and fonts", lambda: spawn("mate-appearance-properties"))
        return p

    # --- Apps ----------------------------------------------------------------------------------
    def page_apps(self):
        p = Page(self, "Apps")
        p.section("Your apps")
        try:
            with open(CATALOGUE) as f:
                catalogue = json.load(f)
        except (OSError, ValueError):
            catalogue = []
        chosen = set(output("nova-os-apps-change", "list").split())
        self.app_checks = {}
        if not catalogue or not os.path.exists("/etc/nova-os/apps.json"):
            p.note("Apps can be added or removed on an installed Nova OS.")
        else:
            p.note("Tick the apps you want, then press Apply. New apps download in the background; "
                   "Nova OS says when they are ready.")
            for app in catalogue:
                check = name(Gtk.CheckButton(label=app["name"]), f"{app['name']}: {app['description']}")
                check.set_tooltip_text(app["description"])
                check.set_active(app["id"] in chosen)
                p.put(check)
                p._remember(check)
                self.app_checks[app["id"]] = check
            p.button("Apply", self.apply_apps, "Asks for your password")
        p.section("Default apps")
        self.defaults_label = p.note("")
        p.button("Make Nova OS apps the defaults", self.make_defaults,
                 "Files for folders, Nova Player for music and video")
        p.button("Choose other default apps", lambda: spawn("mate-default-applications-properties"))
        p.button("Apps that start at sign-in", lambda: spawn("mate-session-properties"))
        self.refresh_defaults()
        return p

    def apply_apps(self):
        wanted = ",".join(sorted(i for i, c in self.app_checks.items() if c.get_active()))

        def work():
            ok = run("nova-os-apps-change", "set", wanted)
            GLib.idle_add(say, "Changing your apps. Nova OS says when they are ready." if ok
                          else "Your apps were not changed")
        threading.Thread(target=work, daemon=True).start()

    def refresh_defaults(self):
        pretty = {"novaplayer.desktop": "Nova Player", "caja-folder-handler.desktop": "Files"}

        def opens(mime):
            app = output("xdg-mime", "query", "default", mime)
            return pretty.get(app, app.replace(".desktop", "") or "nothing")
        self.defaults_label.set_text(f"Folders open in {opens('inode/directory')}. Videos open in "
                                     f"{opens('video/mp4')}. Music opens in {opens('audio/mpeg')}.")

    def make_defaults(self):
        for app, mimes in DEFAULT_APPS.items():
            run("xdg-mime", "default", app, *mimes)
        self.refresh_defaults()
        say("Nova OS apps are now the defaults")

    # --- Accounts, time, gaming, privacy -------------------------------------------------------
    def page_accounts(self):
        p = Page(self, "Accounts")
        user = output("id", "-un")
        full = (output("getent", "passwd", user).split(":") + [""] * 5)[4].split(",")[0]
        host = output("hostname")
        p.note(f"Signed in as {full or user}, user name {user}, on the computer {host}.")
        p.button("Change your password", lambda: spawn("mate-terminal", "--title=Change password", "--", "passwd"))
        p.button("Change your name", lambda: self.ask_and_set(
            "Your name", "Your name, as Nova OS shows it", full, "full-name",
            "Your name is changed.", "Your name could not be changed. Leave out colons and commas."))
        p.button("Change your user name", lambda: self.ask_and_set(
            "User name", "New user name: small letters, numbers, dashes and underscores", user, "user-name",
            "The new user name is used from the next restart. Restart when you are ready.",
            "That user name cannot be used. Start with a small letter, or choose a name not already taken."),
            "Your home folder moves with it at the next restart")
        p.button("Rename this computer", lambda: self.ask_and_set(
            "Computer name", "Computer name: letters, numbers and dashes", host, "computer-name",
            "This computer is renamed.", "That computer name cannot be used. Use letters, numbers and dashes."),
            "The name other devices see on the network")
        p.button("About me", lambda: spawn("mate-about-me"))
        return p

    def ask_and_set(self, title, prompt, current, action, done, failed):
        """A small box to type a new value into; Enter saves it through the root helper."""
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Save", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)
        box.pack_start(Gtk.Label(label=prompt, xalign=0, wrap=True), False, False, 0)
        entry = Gtk.Entry(text=current or "", activates_default=True)
        entry.get_accessible().set_name(title)
        box.pack_start(entry, False, False, 0)
        dialog.show_all()
        say(f"{title}. {prompt}. Now {current or 'empty'}.")
        answer = dialog.run()
        value = entry.get_text().strip()
        dialog.destroy()
        if answer == Gtk.ResponseType.OK and value and value != current:
            self.root(action, value, done=done, failed=failed)

    def page_time(self):
        p = Page(self, "Time & language")
        p.note(time.strftime("It is %H:%M on %A %d %B %Y."))
        p.button("Keyboard layout", lambda: spawn("mate-keyboard-properties"))
        p.button("Keyboard shortcuts", lambda: spawn("nova-shortcuts"))
        return p

    def page_gaming(self):
        p = Page(self, "Gaming")
        p.button("Game mode on or off", lambda: spawn("game-mode"))
        p.button("Steam", lambda: spawn("steam"))
        return p

    def page_privacy(self):
        p = Page(self, "Privacy & security")
        p.switch("Lock the screen when it turns off", get_bool("org.mate.screensaver", "lock-enabled", True),
                 lambda on: set_bool("org.mate.screensaver", "lock-enabled", on))
        p.button("Camera on or off", lambda: spawn("camera-toggle"))
        p.button("Microphone on or off", lambda: spawn("mic-mute"))
        return p

    # --- Stream deck & touchpad ------------------------------------------------------------------
    DECK = "novaos-streamdeck"
    TOUCHPAD = "org.mate.peripherals-touchpad"
    GESTURES = os.path.expanduser("~/.config/novaos/gestures.json")
    # (label, command) for a three-finger swipe. "" is off.
    GESTURE_ACTIONS = [
        ("", "Nothing"),
        ("nova-search", "Nova Search"),
        ("xdotool key ctrl+alt+d", "Show desktop"),
        ("xdotool key alt+Tab", "Switch app"),
        ("xdotool key ctrl+alt+Right", "Next workspace"),
        ("xdotool key ctrl+alt+Left", "Previous workspace"),
        ("volume-up", "Volume up"),
        ("volume-down", "Volume down"),
        ("playerctl play-pause", "Play or pause"),
        ("playerctl next", "Next track"),
        ("playerctl previous", "Previous track"),
        ("nova --talk", "Talk to Nova"),
        ("screenshot", "Screenshot"),
        ("xdotool key alt+F4", "Close window"),
    ]
    GESTURE_DEFAULTS = {"up": "nova-search", "down": "xdotool key ctrl+alt+d",
                        "left": "xdotool key ctrl+alt+Right", "right": "xdotool key ctrl+alt+Left"}
    CUSTOM_HINTS = {
        "cmd": "A command, such as: notify-send Hello",
        "open": "A file, folder or website, such as ~/Music or https://www.youtube.com",
        "type": "Text to type",
        "keys": "Keys pressed together, such as ctrl+shift+t, super+d or alt+f4",
        "say": "Words Linda says",
        "clip": "A soundboard clip number",
        "track": "A Spotify track link",
        "nova": "What Nova should do, in your own words, such as: turn my screen off, or open Spotify",
    }

    def page_streamdeck(self):
        p = Page(self, "Stream deck & touchpad")
        tp = self.TOUCHPAD
        p.section("Touchpad")
        for key, label, default in [
            ("touchpad-enabled", "Touchpad", True),
            ("tap-to-click", "Tap to click", True),
            ("disable-while-typing", "Turn the touchpad off while typing", True),
            ("natural-scroll", "Natural scrolling (content moves with your fingers)", False),
            ("vertical-two-finger-scrolling", "Scroll up and down with two fingers", True),
            ("horizontal-two-finger-scrolling", "Scroll sideways with two fingers", True),
            ("vertical-edge-scrolling", "Scroll along the right edge", False),
        ]:
            p.switch(label, get_bool(tp, key, default), lambda on, k=key: set_bool(tp, k, on))
        p.choice("Two-finger tap", [("3", "Right-click"), ("2", "Middle-click"), ("0", "Nothing")],
                 gget(tp, "two-finger-click") or "3",
                 lambda v: v and run("gsettings", "set", tp, "two-finger-click", v))
        p.choice("Three-finger tap", [("2", "Middle-click"), ("3", "Right-click"), ("0", "Nothing")],
                 gget(tp, "three-finger-click") or "2",
                 lambda v: v and run("gsettings", "set", tp, "three-finger-click", v))
        speed = gget(tp, "motion-acceleration")
        try:
            speed = float(speed)
        except ValueError:
            speed = -1.0
        p.slider("Pointer speed", 50 if speed < 0 else int(speed * 10),
                 lambda v: run("gsettings", "set", tp, "motion-acceleration", str(max(1.0, v / 10))))

        p.section("Three-finger swipes")
        gestures = self.load_gestures()
        for direction, label in (("up", "Swipe up"), ("down", "Swipe down"),
                                 ("left", "Swipe left"), ("right", "Swipe right")):
            current = gestures.get(direction, "")
            options = list(self.GESTURE_ACTIONS) + [("__nova__", "Ask Nova, in your own words...")]
            if current not in dict(options):
                own = current[len("nova --ask "):].strip("'") if current.startswith("nova --ask ") else current
                options.insert(1, (current, f"Your own: {own}"))
            p.choice(f"Three fingers, {label.lower()}", options, current,
                     lambda v, d=direction, t=label: v is not None and self.pick_gesture(d, t, v))
        p.note("Four-finger swipes and Linda's touch gestures are under Stream deck, Trackpad gestures.")

        p.section("Stream deck")
        try:
            data = json.loads(output(self.DECK, "info") or "{}")
        except json.JSONDecodeError:
            data = {}
        if not data.get("actions"):
            p.note("The stream deck service is not running. Restart the computer, then try again.")
            return p
        self.deck_data = data
        opts, state = data["options"], data.get("state") or {}
        p.note("Stream deck is on." if state.get("deck") else
               "Stream deck is paused. Press Control+Alt+Escape to turn it on." if state.get("paused") else
               "Stream deck is off.")
        p.note("With an external keyboard or mouse plugged in, the laptop keys and trackpad run actions. "
               "Control+Alt+Escape turns it off or on at once. It never runs at the lock screen.")
        p.button("Open Stream Deck: every key's tap, double, triple, four taps and hold",
                 lambda: spawn("nova-streamdeck"))
        p.button("Turn stream deck off or on now", lambda: (self.deck_set("toggle"), False)[1])
        p.switch("Stream deck", opts["enabled"], lambda on: self.deck_set("set", "enabled", "on" if on else "off"),
                 "With an external keyboard or mouse plugged in, the laptop keys run actions")
        p.choice("Turns on with", [("typed", "External keyboard, once it has typed"),
                                   ("keyboard", "Any device with keys"), ("any", "External keyboard or mouse"),
                                   ("mouse", "External mouse only")], opts["trigger"],
                 lambda v: v and self.deck_set("set", "trigger", v))
        p.choice("Trackpad gestures", [("deck", "With the stream deck"), ("always", "Always (no pointer from the trackpad)"),
                                       ("off", "Off")], opts["trackpad"],
                 lambda v: v and self.deck_set("set", "trackpad", v))
        p.switch("Say the app a key opens", opts["announce"],
                 lambda on: self.deck_set("set", "announce", "on" if on else "off"))

        p.section("Stream deck devices")
        p.note(f"Laptop keyboard: {state.get('keyboard') or 'not found'}.")
        p.note(f"Trackpad: {state.get('trackpad') or 'not found'}.")
        devices = state.get("devices") or []
        if not devices:
            p.note("No external keyboard or mouse plugged in.")
        ignored, pads = set(data.get("ignore") or []), set(data.get("pads") or [])
        names = {d["name"] for d in devices}
        for d in devices:
            n = d["name"]
            typed = "" if d["kind"] != "keyboard" or d.get("typed") else ", not typed on yet"
            p.switch(f"{n}, external {d['kind']}{typed}, turns on the stream deck", n not in ignored,
                     lambda on, n=n: self.deck_set("ignore", n, "off" if on else "on"))
            if d["kind"] == "keyboard":
                p.switch(f"{n} is a stream deck all the time", n in pads,
                         lambda on, n=n: self.deck_pad(n, on),
                         "For a macro pad or numpad: its keys always run actions")
        for n in sorted(ignored - names):
            p.switch(f"{n}, not plugged in, turns on the stream deck", False,
                     lambda on, n=n: self.deck_set("ignore", n, "off" if on else "on"))
        for n in sorted(pads - names):
            p.switch(f"{n}, not plugged in, is a stream deck all the time", True,
                     lambda on, n=n: self.deck_pad(n, on))
        p.button("Check devices again", lambda: self.reopen_page("streamdeck", "Devices checked"))

        for deck in data["decks"]:
            p.section("Laptop keys" if deck["id"] == "laptop" else f"{deck['name']} keys")
            p.button("Add a laptop key by pressing it" if deck["id"] == "laptop" else f"Add a {deck['name']} key by pressing it",
                     lambda d=deck: self.deck_learn(d),
                     "Any key on any keyboard the stream deck uses: numpad, media keys, F13 and up")
            for code, key, current, label in deck["keys"]:
                p.choice(key, self.deck_options(current, label), current,
                         lambda v, c=code, k=key, d=deck["id"]: self.deck_pick(("set-key", str(c)), d, k, v))
        p.section("Trackpad gestures")
        for gid, gesture, current, label in data["gestures"]:
            p.choice(gesture.capitalize(), self.deck_options(current, label), current,
                     lambda v, g=gid, n=gesture: self.deck_pick(("set-gesture", g), None, n, v))
        p.button("Reset keys and gestures to the defaults", self.reset_deck)
        return p

    def load_gestures(self):
        try:
            with open(self.GESTURES) as fh:
                items = json.load(fh)
        except (OSError, ValueError):
            return dict(self.GESTURE_DEFAULTS)
        found = {}
        for item in items:
            if item.get("type") == "swipe" and item.get("fingers") == 3:
                found[item.get("direction")] = item.get("command", "") if item.get("enabled", True) else ""
        return {d: found.get(d, "") for d in ("up", "down", "left", "right")}

    def pick_gesture(self, direction, title, value):
        if value == "__nova__":
            self.deck_data = getattr(self, "deck_data", None) or {"custom": [["nova", "Ask Nova"]], "linda": []}
            words = self.deck_value("nova", f"three fingers, {title.lower()}")
            if not words:
                return False
            import shlex
            value = "nova --ask " + shlex.quote(words)
            self.save_gesture(direction, value)
            GLib.idle_add(self.reopen_page, "streamdeck", "Saved")
            return False
        return self.save_gesture(direction, value)

    def save_gesture(self, direction, command):
        gestures = self.load_gestures()
        gestures[direction] = command
        items = [{"enabled": bool(c), "type": "swipe", "direction": d, "fingers": 3,
                  "name": dict(self.GESTURE_ACTIONS).get(c, c), "command": c or "true"}
                 for d, c in gestures.items()]
        os.makedirs(os.path.dirname(self.GESTURES), exist_ok=True)
        with open(self.GESTURES, "w") as fh:
            json.dump(items, fh, indent=1)
        threading.Thread(target=run, args=("novaos-gestures", "restart"), daemon=True).start()
        return False

    def deck_set(self, *args):
        threading.Thread(target=run, args=(self.DECK, *args), daemon=True).start()

    def deck_options(self, current, label):
        actions = [tuple(a) for a in self.deck_data["actions"]]
        custom = [(f"custom:{k}", f"{v}...") for k, v in self.deck_data["custom"]]
        if current.startswith("app:"):
            label = "App: " + self.app_name(current[4:])
        own = [(current, label)] if ":" in current else []
        return own + actions + custom

    @staticmethod
    def app_name(app_id):
        try:
            info = Gio.DesktopAppInfo.new(app_id + ".desktop")
        except (AttributeError, TypeError):
            info = next((a for a in Gio.AppInfo.get_all() if a.get_id() == app_id + ".desktop"), None)
        return info.get_display_name() if info else app_id

    def deck_pad(self, pad, on):
        def work():
            run(self.DECK, "pad", pad, "on" if on else "off")
            GLib.idle_add(self.reopen_page, "streamdeck", f"{pad} keys added" if on else "Saved")
        threading.Thread(target=work, daemon=True).start()

    def deck_pick(self, verb, deck, title, value):
        """Saves a choice; one of the "..." choices first asks for its value."""
        if not value or value == "custom:":
            return
        if value.startswith("custom:"):
            kind = value.split(":", 1)[1]
            got = self.deck_value(kind, title)
            if not got:
                return
            value = f"{kind}:{got}"
        args = [*verb, value] + ([deck] if deck and deck != "laptop" else [])
        threading.Thread(target=run, args=(self.DECK, *args), daemon=True).start()
        if value.split(":", 1)[0] in self.CUSTOM_HINTS or value.startswith(("app:", "linda:")):
            say("Saved")

    def deck_value(self, kind, title):
        """Asks for the value of an action of the user's own: an app, a Linda command, or text."""
        label = dict(self.deck_data["custom"]).get(kind, kind)
        dialog = Gtk.Dialog(title=f"{label} for {title}", transient_for=self, modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(12)
        caption = Gtk.Label(label=f"{label} for {title}", xalign=0)
        box.pack_start(caption, False, False, 0)
        if kind in ("app", "linda"):
            widget = Gtk.ComboBoxText()
            if kind == "app":
                apps = sorted((a for a in Gio.AppInfo.get_all() if a.should_show() and a.get_id()),
                              key=lambda a: a.get_display_name().lower())
                for a in apps:
                    widget.append(a.get_id().removesuffix(".desktop"), a.get_display_name())
            else:
                for word in self.deck_data["linda"]:
                    widget.append(word, word)
            widget.set_active(0)
            get = widget.get_active_id
        else:
            hint = Gtk.Label(label=self.CUSTOM_HINTS.get(kind, ""), xalign=0)
            hint.set_line_wrap(True)
            box.pack_start(hint, False, False, 0)
            widget = name(Gtk.Entry(activates_default=True), f"{label} for {title}")
            widget.set_tooltip_text(self.CUSTOM_HINTS.get(kind, ""))
            get = lambda: widget.get_text().strip()  # noqa: E731
        label_for(caption, widget)
        box.pack_start(widget, False, False, 6)
        dialog.show_all()
        widget.grab_focus()
        answer = dialog.run()
        value = get() if answer == Gtk.ResponseType.OK else None
        dialog.destroy()
        return value

    def deck_learn(self, deck):
        """Add a key: the next key pressed (on a keyboard the stream deck holds, or this window) is the one."""
        dialog = Gtk.Dialog(title="Press the key", transient_for=self, modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL)
        text = name(Gtk.Label(label="Press the key to set. Escape cancels.", xalign=0), "Press the key to set")
        dialog.get_content_area().set_border_width(12)
        dialog.get_content_area().pack_start(text, False, False, 6)
        proc = subprocess.Popen([self.DECK, "learn", "30"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True)
        found = {}
        state = (self.deck_data.get("state") or {})
        # Keys typed into this window are the laptop's only while it is not a stream deck.
        window_keys = deck["id"] == "laptop" and not state.get("deck")

        def on_key(_w, event):
            if event.keyval == Gdk.KEY_Escape:
                dialog.response(Gtk.ResponseType.CANCEL)
                return True
            if not window_keys:
                return False
            found.update(deck="laptop", code=event.hardware_keycode - 8)
            dialog.response(Gtk.ResponseType.OK)
            return True

        def wait():
            out = proc.communicate()[0]
            try:
                found.update(json.loads(out))
                GLib.idle_add(dialog.response, Gtk.ResponseType.OK)
            except (ValueError, TypeError):
                pass
        dialog.connect("key-press-event", on_key)
        threading.Thread(target=wait, daemon=True).start()
        dialog.show_all()
        threading.Thread(target=say, args=("Press the key to set",), daemon=True).start()
        answer = dialog.run()
        dialog.destroy()
        if proc.poll() is None:
            import signal
            proc.send_signal(signal.SIGINT)
        if answer != Gtk.ResponseType.OK or "code" not in found:
            return
        target = found.get("deck") or deck["id"]
        key = found.get("name") or f"key {found['code']}"
        target_deck = next((d for d in self.deck_data["decks"] if d["id"] == target), deck)
        current = next((r[2] for r in target_deck["keys"] if r[0] == found["code"]), "none")
        value = self.deck_choose(key, current)
        if not value:
            return
        args = ["set-key", str(found["code"]), value] + ([target] if target != "laptop" else [])
        run(self.DECK, *args)
        self.reopen_page("streamdeck", f"{key} set")

    def deck_choose(self, key, current):
        dialog = Gtk.Dialog(title=f"Action for {key}", transient_for=self, modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Next", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        combo = Gtk.ComboBoxText()
        for value, text in self.deck_options(current, current):
            combo.append(value, text)
        if not combo.set_active_id(current):
            combo.set_active(0)
        caption = Gtk.Label(label=f"Action for {key}", xalign=0)
        label_for(caption, combo)
        dialog.get_content_area().set_border_width(12)
        dialog.get_content_area().pack_start(caption, False, False, 0)
        dialog.get_content_area().pack_start(combo, False, False, 6)
        dialog.show_all()
        combo.grab_focus()
        answer = dialog.run()
        value = combo.get_active_id() if answer == Gtk.ResponseType.OK else None
        dialog.destroy()
        if value and value.startswith("custom:"):
            kind = value.split(":", 1)[1]
            got = self.deck_value(kind, key)
            value = f"{kind}:{got}" if got else None
        return value

    def reset_deck(self):
        def work():
            run(self.DECK, "reset")
            GLib.idle_add(self.reopen_page, "streamdeck", "Stream deck reset")
        threading.Thread(target=work, daemon=True).start()

    def reopen_page(self, key, message):
        old = self.stack.get_child_by_name(key)
        self.pages.pop(key, None)
        if old is not None:
            old.destroy()
        self.open_category(key)
        say(message)
        return False

    # --- Nova apps: every Nova OS app's own settings ------------------------------------------
    AUTOSTART = os.path.expanduser("~/.config/autostart")
    SEARCH_SETTINGS = os.path.join(GLib.get_user_config_dir(), "nova-search", "settings.json")

    def starts_at_sign_in(self, desktop, system_default):
        """Whether an app starts with the session: the user's own autostart file wins over the system's."""
        path = os.path.join(self.AUTOSTART, desktop)
        try:
            with open(path) as fh:
                text = fh.read()
        except OSError:
            return system_default
        return "Hidden=true" not in text and "X-MATE-Autostart-enabled=false" not in text

    def set_sign_in(self, desktop, title, command, on):
        os.makedirs(self.AUTOSTART, exist_ok=True)
        with open(os.path.join(self.AUTOSTART, desktop), "w") as fh:
            fh.write(f"[Desktop Entry]\nType=Application\nName={title}\nExec={command}\n"
                     f"NoDisplay=true\nHidden={'false' if on else 'true'}\n")
        return False

    def search_settings(self):
        try:
            with open(self.SEARCH_SETTINGS) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def set_search(self, key, value):
        data = self.search_settings()
        data[key] = value
        os.makedirs(os.path.dirname(self.SEARCH_SETTINGS), exist_ok=True)
        with open(self.SEARCH_SETTINGS, "w") as fh:
            json.dump(data, fh)
        return False

    def clear_search_history(self):
        try:
            os.remove(os.path.join(GLib.get_user_data_dir(), "nova-search", "history.json"))
        except OSError:
            pass
        say("Search history cleared")

    def page_nova(self):
        p = Page(self, "Nova apps")
        have = lambda cmd: bool(GLib.find_program_in_path(cmd))  # noqa: E731

        p.section("Nova Search")
        s = self.search_settings()
        p.switch("Linda reads the best match as I type", s.get("speak_best", True),
                 lambda on: self.set_search("speak_best", on))
        p.switch("Learn from what I open, so it ranks higher", s.get("learn", True),
                 lambda on: self.set_search("learn", on))
        p.switch("Search files in my home folder", s.get("files", True),
                 lambda on: self.set_search("files", on))
        p.switch("Allow small typos", s.get("typos", True),
                 lambda on: self.set_search("typos", on))
        p.switch("Calculator answers", s.get("calculator", True),
                 lambda on: self.set_search("calculator", on))
        p.switch("Google search result", s.get("web", True),
                 lambda on: self.set_search("web", on))
        p.button("Clear search history", self.clear_search_history)

        if have("nova"):
            p.section("Nova assistant")
            p.switch("Start Nova at sign-in", self.starts_at_sign_in("nova.desktop", True),
                     lambda on: self.set_sign_in("nova.desktop", "Nova", "nova --background", on),
                     "Needed for \"Hey Nova\" and the Nova shortcuts to work straight away")
            p.button("Nova's own settings (Ctrl+Shift+Comma)", lambda: spawn("nova", "--settings"))
            p.button("What Nova remembers", lambda: spawn("xdg-open", os.path.expanduser("~/.local/share/nova/memory.json")))
            if have("nova-chrome-setup"):
                p.button("Add Nova to Chrome", lambda: spawn("nova-chrome-setup"))

        if have("nova-overlay"):
            p.section("Nova Overlay")
            p.switch("Start Nova Overlay at sign-in", self.starts_at_sign_in("nova-overlay.desktop", False),
                     lambda on: self.set_sign_in("nova-overlay.desktop", "Nova Overlay", "nova-overlay --startup", on),
                     "Off: Ctrl+Alt+A starts it when you need it")
            p.button("Show Nova Overlay now (Ctrl+Alt+A)", lambda: spawn("nova-overlay-hotkey"))

        if have("nova-drop"):
            p.section("Nova Drop")
            p.switch("Start Nova Drop at sign-in", self.starts_at_sign_in("novadrop-launcher.desktop", True),
                     lambda on: self.set_sign_in("novadrop-launcher.desktop", "Nova Drop", "nova-drop --background", on),
                     "Lets the iPhone app reach the computer without opening Nova Drop first")
            p.button("Open Nova Drop", lambda: spawn("nova-drop"))

        p.section("Goontionary")
        g = "novaos-goontionary"
        p.switch("Goontionary (triple-tap Alt or the Copilot key)", output(g, "status") != "off",
                 lambda on: spawn(g, "on" if on else "off"))
        p.switch("Show one at the first sign-in of the day", output(g, "daily") != "off",
                 lambda on: spawn(g, "daily", "on" if on else "off"))
        p.button("Show one now", lambda: spawn(g, "--menu"))

        p.section("Voice and microphone")
        sb = "novaos-soundboard"
        voices = output(sb, "voices").split() or ["normal"]
        p.choice("Voice effect (Ctrl+Alt+V changes it)", [(v, v.replace("-", " ").capitalize()) for v in voices],
                 output(sb, "voice") or "normal", lambda v: v and spawn(sb, "voice", v))
        p.choice("Noise cancelling", [("off", "Off"), ("light", "Light"), ("medium", "Medium"),
                                      ("strong", "Strong: only your voice")],
                 output(sb, "noise") or "off", lambda v: v and spawn(sb, "noise", v))
        p.switch("Hear yourself, with the voice effect", output(sb, "hear") == "on",
                 lambda on: spawn(sb, "hear", "on" if on else "off"),
                 "Use headphones: through the speakers it echoes")
        p.switch("Soundboard clips go into the microphone", output(sb, "mix") != "off",
                 lambda on: spawn(sb, "mix", "on" if on else "off"),
                 "People in calls and games hear the clips")
        p.note("Apps record from \"Microphone and soundboard\". It stays when a headset goes in or out.")

        p.section("Sound tools")
        p.switch("Soundboard clips into the microphone", self.starts_at_sign_in("novaos-soundboard.desktop", True),
                 lambda on: self.set_sign_in("novaos-soundboard.desktop", "Soundboard", "novaos-soundboard watch", on))
        p.button("Soundboard", lambda: spawn("nova-soundboard"))
        p.button("Soundboard popup (Ctrl+Win+S)", lambda: spawn("nova-soundpad"))
        p.button("Audio Centre", lambda: spawn("nova-audio"))
        p.button("Keyboard Shortcuts", lambda: spawn("nova-shortcuts"))
        return p

    # --- Accessibility -------------------------------------------------------------------------
    def page_accessibility(self):
        p = Page(self, "Accessibility")
        linda_on = run("pgrep", "-u", str(os.getuid()), "-f", "linda")
        p.switch("Linda screen reader (Ctrl+Alt+N)", linda_on, lambda _on: spawn("screen-reader-toggle"))
        p.button("Restart Linda (Ctrl+Win+Alt+S)", lambda: spawn("novaos-backup-reader"))
        p.switch("Activity log (Ctrl+Shift+Win+Alt+D)",
                 os.path.exists(os.path.expanduser("~/.config/nova-os/activity-log.on")),
                 lambda on: spawn("novaos-activity-log", "on" if on else "off"),
                 "Records what Linda says, the keys it hears and system errors")
        off = os.path.expanduser("~/.config/nova-os/notify-speak.off")

        def notify_speak(on):
            os.makedirs(os.path.dirname(off), exist_ok=True)
            if on and os.path.exists(off):
                os.remove(off)
            elif not on:
                open(off, "w").close()
        p.switch("Linda reads notifications", not os.path.exists(off), notify_speak,
                 "App, title and text of each one; quiet during Do Not Disturb")
        p.section("Vision")
        theme = gget("org.mate.interface", "gtk-theme").strip("'")
        p.switch("High contrast", theme == CONTRAST_THEME,
                 lambda on: run("gsettings", "set", "org.mate.interface", "gtk-theme", CONTRAST_THEME if on else DARK_THEME))
        dpi = gget("org.mate.font-rendering", "dpi")
        p.switch("Larger text", dpi not in ("", "0.0", "96.0"),
                 lambda on: run("gsettings", "set", "org.mate.font-rendering", "dpi", "120.0" if on else "96.0"))
        p.section("Keyboard")
        p.switch("Sticky keys", get_bool("org.mate.accessibility-keyboard", "stickykeys-enable"),
                 lambda on: set_bool("org.mate.accessibility-keyboard", "stickykeys-enable", on))
        p.button("On-screen keyboard", lambda: spawn("onboard"))
        p.button("More accessibility settings", lambda: spawn("mate-at-properties"))
        return p


GLib.set_prgname("nova-settings")
window = Settings(sys.argv[1] if len(sys.argv) > 1 else "")
window.connect("destroy", Gtk.main_quit)
window.show_all()
Gtk.main()
