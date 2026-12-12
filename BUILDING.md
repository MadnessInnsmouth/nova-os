# Building the Nova OS stick

The Nova OS stick is a USB installer. It starts a live Nova OS desktop and opens Nova OS Setup,
which installs Nova OS onto the computer. These steps build the stick image (`nova-stick.iso`)
from this repository and write it to a USB stick.

The source is in the `nixos/` folder.

## Rebuilding (after the first time)

In the `nova-os` folder, one command gets the newest Nova OS from GitHub, builds the stick and puts
it at `~/nova-stick.iso` with its SHA-256:

```bash
./build-stick.sh
```

## What you need

- A 64-bit x86 PC running Linux (any distribution: Arch, CachyOS, Ubuntu, Fedora, NixOS...), or
  Windows 10/11 with WSL2. Nix, the build tool, only runs on Linux.
- 60 GB free disk space and 8 GB RAM or more.
- Internet. The build downloads about 7 GB of ready-made packages from cache.nixos.org and
  compiles Nova OS's own apps (they are not on cache.nixos.org).
- A USB stick of 8 GB or more. Writing the image erases everything on it.

The stick carries the whole Nova OS ready-built, so the first build takes longer than it used to
(the apps compile here, once, instead of on every computer during Setup).

Time: about 20 to 40 minutes on a recent 16 to 24 core PC with fast internet, 1 to 2 hours on a
4-core laptop.

## 1. Install Nix

On Linux, in a terminal:

```bash
sh <(curl -L https://nixos.org/nix/install) --daemon
```

Close the terminal and open a new one. Then turn on flakes:

```bash
echo "experimental-features = nix-command flakes" | sudo tee -a /etc/nix/nix.conf
sudo systemctl restart nix-daemon
```

On NixOS, add `nix.settings.experimental-features = [ "nix-command" "flakes" ];` to your
configuration and run `sudo nixos-rebuild switch` instead.

On Windows: install WSL2 with Ubuntu first (`wsl --install -d Ubuntu-24.04` in an administrator
PowerShell, then restart), open Ubuntu, and run the Linux steps inside it. Keep the build inside
the Linux home folder (`~`), not under `/mnt/c`, or it runs many times slower.

## 2. Get the source

```bash
git clone https://github.com/GOONERS-LLC/nova-os.git
cd nova-os
```

## 3. Optional: update and report keys

Without keys the stick builds and installs normally, but the installed Nova OS has no automatic
updates and no error reports. The owner's builds put two SSH deploy keys here (never commit them;
git ignores this folder):

```text
nixos/secrets/update_key   read-only deploy key for Nova OS Update
nixos/secrets/report_key   deploy key for error reports
```

Every copy of a stick carries these keys, so anyone with the stick can read them.

## 4. Build

From the `nova-os` folder:

```bash
nix build "path:$PWD/nixos#nixosConfigurations.installer.config.system.build.isoImage" -L --out-link iso
```

`path:` makes Nix include the untracked `nixos/secrets/` folder; plain `./nixos` would leave the
keys out. `-L` shows the build log. The finished image is in `iso/iso/`:

```bash
ls -lh iso/iso/*.iso
```

On WSL, copy it to Windows to write it from there:

```bash
cp iso/iso/*.iso /mnt/c/Users/$(cmd.exe /c echo %USERNAME% 2>/dev/null | tr -d '\r')/Downloads/
```

## 5. Write it to a USB stick

This erases the whole stick. Check the device name twice.

Linux: find the stick by its size with `lsblk`, then (replace `sdX` with the stick, for example `sdb`):

```bash
sudo dd if=$(ls iso/iso/*.iso) of=/dev/sdX bs=4M status=progress oflag=direct conv=fsync
```

Windows: open the `.iso` with balenaEtcher, or with Rufus and choose "DD Image mode" when asked.

## 6. Install

1. Plug the stick in and start the computer from it (the boot menu key is usually F12, F11, F9,
   F8 or Esc). Secure Boot must be off.
2. Nova OS Setup opens by itself. Connect to Wi-Fi from the network icon in the top bar.
3. Setup offers, best first: an empty or ext4 partition, a partition labelled NovaOS, or
   Nova OS, a Windows (NTFS) partition to replace, or a whole disk to erase.
4. Setup copies Nova OS from the stick (about 15 minutes, no internet needed) and restarts into
   it. The Wi-Fi network chosen in Setup is saved, so the installed Nova OS is online at once.
   Other apps (Chrome, Steam...) are chosen at the first sign-in and download then.

## Building on GitHub instead

`.github/workflows/nova-stick.yml` builds the same image on a GitHub runner and publishes it as a
pre-release, split into parts under 2 GB. Start it by pushing a tag that begins with `build-stick-`:

```bash
git tag build-stick-$(date +%Y-%m-%d-%H%M)
git push origin --tags
```

Join the parts after downloading them: `cat nova-stick.iso.part* > nova-stick.iso` on Linux or
Mac, `copy /b nova-stick.iso.part0 + nova-stick.iso.part1 nova-stick.iso` on Windows.

## Checking a change before building

The tests run Nova OS in virtual machines (needs KVM, so Linux on real hardware):

```bash
nix build "path:$PWD/nixos#checks.x86_64-linux.setup" -L
```
