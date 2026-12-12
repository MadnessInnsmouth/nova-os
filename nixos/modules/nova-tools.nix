# Nova OS's own settings windows, for MATE:
# Audio Centre and Soundboard (nova-audio) and Keyboard Shortcuts (nova-shortcuts).
# Part of the base system: they are where sound and shortcuts are changed.
{ pkgs, lib, ... }:
let
  python = pkgs.python3.withPackages (ps: [ ps.pygobject3 ]);
  linda-speak = pkgs.callPackage ../pkgs/linda-speak.nix { };

  # The app list Settings shows (same as Nova OS Setup's).
  catalogue = pkgs.writeText "nova-apps-catalogue.json" (builtins.toJSON (map
    (a: { inherit (a) id name description checked; })
    (builtins.filter (a: !(a.core or false)) (import ../apps-catalogue.nix { inherit pkgs lib; }))));

  # A one-file PyGObject GTK 3 window as a command with a menu entry.
  gtkApp = { pname, src, script, desktop, path ? [ ], substitutions ? [ ], env ? "" }:
    pkgs.stdenvNoCC.mkDerivation {
      inherit pname src;
      version = "1.0";
      nativeBuildInputs = [ pkgs.wrapGAppsHook3 pkgs.gobject-introspection ];
      buildInputs = [ pkgs.gtk3 pkgs.glib pkgs.mate.mate-settings-daemon pkgs.mate.marco pkgs.mate.mate-control-center ];
      dontBuild = true;
      installPhase = ''
        install -Dm755 ${script} $out/bin/${pname}
        substituteInPlace $out/bin/${pname} --replace-fail '#!/usr/bin/env python3' '#!${python}/bin/python3' \
          ${lib.concatMapStringsSep " " (s: "--replace-fail ${lib.escapeShellArg s.from} ${lib.escapeShellArg s.to}") substitutions}
        install -Dm644 /dev/stdin $out/share/applications/${pname}.desktop <<'DESKTOP'
        ${desktop}
        DESKTOP
      '';
      preFixup = ''
        gappsWrapperArgs+=(--prefix PATH : ${lib.makeBinPath ([ linda-speak ] ++ path)} ${env})
      '';
    };

  nova-audio = gtkApp {
    pname = "nova-audio";
    src = ../apps/nova-audio;
    script = "nova_audio.py";
    path = with pkgs; [ pulseaudio wireplumber pipewire ];
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Audio Centre
      GenericName=Sound
      Comment=Speakers, microphone, each app's volume and the start-up sound
      Exec=nova-audio
      Icon=multimedia-volume-control
      Terminal=false
      Categories=AudioVideo;Audio;Settings;
      Keywords=sound;audio;volume;speakers;headphones;microphone;mic;output;input;mixer;
    '';
  };

  # The small soundboard popup on Control+Super+S (modules/keybindings.nix).
  nova-soundpad = gtkApp {
    pname = "nova-soundpad";
    src = ../apps/nova-audio;
    script = "nova_soundpad.py";
    path = with pkgs; [ pulseaudio ];
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Soundboard Popup
      Comment=The soundboard's clips and microphone controls in a small window (Control+Super+S)
      Exec=nova-soundpad
      Icon=audio-x-generic
      Terminal=false
      Categories=AudioVideo;Audio;
      Keywords=soundboard;clips;noise;cancelling;microphone;voice;popup;
    '';
  };

  nova-soundboard = gtkApp {
    pname = "nova-soundboard";
    src = ../apps/nova-audio;
    script = "nova_soundboard.py";
    path = with pkgs; [ pulseaudio ];
    substitutions = [ { from = "/usr/share/sounds/nova/soundboard-clip.mp3"; to = "${../files/sounds/soundboard-clip.mp3}"; } ];
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Soundboard
      Comment=Clips that play to your speakers and into your microphone
      Exec=nova-soundboard
      Icon=audio-x-generic
      Terminal=false
      Categories=AudioVideo;Audio;
      Keywords=soundboard;clips;sounds;meme;discord;call;game;microphone;
    '';
  };

  nova-shortcuts = gtkApp {
    pname = "nova-shortcuts";
    src = ../apps/nova-shortcuts;
    script = "nova_shortcuts.py";
    path = with pkgs; [ dconf ];
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Keyboard Shortcuts
      Comment=See and change every Nova OS keyboard shortcut
      Exec=nova-shortcuts
      Icon=preferences-desktop-keyboard-shortcuts
      Terminal=false
      Categories=Settings;
      Keywords=shortcut;keys;hotkey;keybinding;rebind;
    '';
  };

  nova-settings = gtkApp {
    pname = "nova-settings";
    src = ../apps/nova-settings;
    script = "nova_settings.py";
    env = "--set NOVA_APPS_CATALOGUE ${catalogue}";
    path = with pkgs; [ pulseaudio wireplumber networkmanager bluez power-profiles-daemon xdg-utils procps glib getent hostname ];
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Settings
      GenericName=Nova OS Settings
      Comment=Sound, display, Wi-Fi, Bluetooth, apps, Linda and every other setting
      Exec=nova-settings %u
      Icon=preferences-system
      Terminal=false
      Categories=Settings;
      Keywords=settings;control panel;preferences;wifi;bluetooth;sound;display;apps;linda;battery;power;
    '';
  };
  # Choose your apps: opens at the first sign-in after Setup (autostart below).
  # Joining a Wi-Fi network, read by Linda (Settings, Network; Super+W is not taken by it).
  nova-wifi = gtkApp {
    pname = "nova-wifi";
    src = ../apps/nova-wifi;
    script = "nova_wifi.py";
    path = [ pkgs.networkmanager ];
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Wi-Fi
      GenericName=Connect to Wi-Fi
      Comment=Find and join a Wi-Fi network
      Exec=nova-wifi
      Icon=network-wireless
      Terminal=false
      Categories=Network;Settings;
      Keywords=wifi;wi-fi;wireless;network;internet;connect;hotspot;
    '';
  };

  nova-first-apps = gtkApp {
    pname = "nova-first-apps";
    src = ../apps/nova-first-apps;
    script = "nova_first_apps.py";
    env = "--set NOVA_APPS_CATALOGUE ${catalogue}";
    path = with pkgs; [ libnotify coreutils ];
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Choose your apps
      Comment=Pick the apps to download, such as Chrome, Steam and Discord
      Exec=nova-first-apps
      Icon=system-software-install
      Terminal=false
      Categories=Settings;
    '';
  };
  nova-streamdeck = gtkApp {
    pname = "nova-streamdeck";
    src = ../apps/nova-streamdeck;
    script = "nova_streamdeck.py";
    desktop = ''
      [Desktop Entry]
      Type=Application
      Name=Stream Deck
      Comment=What each laptop key does: tap, double, triple and four taps, and press and hold
      Exec=nova-streamdeck
      Icon=input-keyboard
      Terminal=false
      Categories=Utility;Settings;
      Keywords=stream deck;macro;soundboard;keys;hotkeys;shortcuts;
    '';
  };
in
{
  environment.etc."xdg/autostart/nova-first-apps.desktop".text = ''
    [Desktop Entry]
    Type=Application
    Name=Choose your apps
    NoDisplay=true
    Exec=${nova-first-apps}/bin/nova-first-apps --first
  '';
  environment.systemPackages = [ nova-audio nova-soundboard nova-soundpad nova-shortcuts nova-settings nova-first-apps nova-wifi nova-streamdeck pkgs.onboard pkgs.pavucontrol ];

  # Settings' Bluetooth button opens Blueman.
  services.blueman.enable = true;
}
