# superstrike-tray

Tray icon, settings window and low-battery notifications for the
**Logitech G PRO X2 SUPERSTRIKE** on Linux. No G HUB needed.

![Settings window](assets/screenshot.png)

- **Tray icon** — a mouse outline that fills with the battery level: amber at 20% and
  below, red at 10% and below, green with a bolt while charging, dashed grey when the
  mouse is off or asleep.
- **Settings window** — sliders for click haptics (1–6) and actuation point (1–10),
  per button or linked. Changes apply as you move a slider.
- **DPI selector** — switch between the DPI presets of the mouse's onboard profile
  (400 / 800 / 1600 / 3200 by default).
- **Polling rate switcher** — 125 to 8000 Hz. This puts the mouse in host mode (see
  the notes below); one click returns it to its onboard profile.
- **Low-battery notifications** — one each time the charge drops to 20%, 10% and 5%.
- **Autostart** — starts hidden in the tray at login.
- **CLI** — `superstrike-hits` for scripts and terminals.

The haptics/actuation protocol (HID++ feature `0x1B0C`) and the `superstrike-hits.py`
CLI come from
[kazehana99k's reverse-engineering work](https://github.com/kazehana99k/Logitech-PRO-X2-SUPERSTRIKE-Linux-haptics-actuation-control-);
see [PROTOCOL.md](PROTOCOL.md). This repo adds the tray app and an installer on top.

## Requirements

- The mouse paired to its LIGHTSPEED receiver (`046d:c54d`).
- Python 3 with PyGObject, GTK 3, libappindicator (GTK 3) and libnotify.
- A tray that speaks StatusNotifierItem (KDE, waybar, noctalia, GNOME with the
  AppIndicator extension, …) and a notification daemon.
- A kernel with `hid-logitech-hidpp` (any recent one) for the battery level.

Arch / CachyOS:

```bash
sudo pacman -S --needed python-gobject gtk3 libappindicator libnotify
```

Debian / Ubuntu:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-appindicator3-0.1 gir1.2-notify-0.7
```

## Install

```bash
git clone https://github.com/BuckanovNikita/superstrike-tray.git
cd superstrike-tray
./install.sh
superstrike-tray --hidden   # or just log out and back in
```

`install.sh` copies everything to `~/.local/share/superstrike-hits`, links
`superstrike-hits` and `superstrike-tray` into `~/.local/bin`, adds a launcher entry and
an autostart entry, and installs the udev rule (the only step that asks for sudo; skip
it with `./install.sh --no-udev`).

The udev rule gives the logged-in user access to Logitech hidraw devices, so nothing
runs as root. Its fallback line covers every Logitech hidraw device, not only this
receiver; delete that line from `42-logitech-superstrike.rules` before installing if
you want it narrower (wired mode may then need its own product ID).

`./uninstall.sh` removes all of it.

### Arch package

The `packaging/aur` directory contains the `superstrike-tray-git` recipe.
Build it with `makepkg -si` in that directory. The package installs both commands
in `/usr/bin`, the device rule in `/usr/lib/udev/rules.d`, and the settings
launcher in the applications menu. XDG sessions start the tray hidden at login
through `/etc/xdg/autostart/superstrike-tray.desktop`. To disable it for one
account, copy this entry to `${XDG_CONFIG_HOME:-$HOME/.config}/autostart/` and set
`Hidden=true` under `[Desktop Entry]`. Remove the package with
`pacman -R superstrike-tray-git`.

## Usage

Click the tray icon for the battery level and **Settings…**, or launch
"SUPERSTRIKE Settings" from your app launcher.

On tiling compositors the settings window has a fixed size, so it floats.

From a terminal:

```bash
superstrike-hits --get               # read current per-button settings
superstrike-hits --haptics 4         # click haptics level 4, both buttons
superstrike-hits --actuation 7       # actuation point level 7
superstrike-hits --haptics 6 --left  # left button only
```

## Notes and limits

- Tested on one setup: CachyOS, Hyprland, noctalia shell, wireless via the receiver.
- The battery level is read from `/sys/class/power_supply/hidpp_battery_*` every
  30 seconds.
- The settings are stored on the mouse; the tray app does not re-apply them on
  reconnect.
- DPI can only be switched between the onboard profile's presets. Setting an arbitrary
  DPI is refused by the mouse while its onboard profile is active, and editing the
  presets themselves is not implemented.
- The mouse refuses a polling-rate change while its onboard profile is active, so
  picking a rate switches it to host mode. Nothing is written to the mouse's flash;
  the chosen rate is saved in `~/.config/superstrike-tray.json` and re-applied when the
  tray app starts or sees the mouse reconnect. "Back to onboard profile" undoes it.
  The tray restores the selected rate on wake or receiver reconnection.
- Rapid trigger is not exposed (its field in the protocol is not fully understood yet).

## Credits

Huge thanks to [**kazehana99k**](https://github.com/kazehana99k), who reverse-engineered
the HITS protocol (HID++ feature `0x1B0C`) from USB captures of G HUB and wrote the
original CLI. None of this would exist without that work. `superstrike-hits.py`,
`PROTOCOL.md` and the udev rule are theirs, included unchanged under the MIT license.

Original project:
[Logitech-PRO-X2-SUPERSTRIKE-Linux-haptics-actuation-control-](https://github.com/kazehana99k/Logitech-PRO-X2-SUPERSTRIKE-Linux-haptics-actuation-control-)
— if this tool is useful to you, go star it.

## Disclaimer

An independent community project, not affiliated with or endorsed by Logitech.
Product names are trademarks of their owners and are used only to describe hardware
compatibility. Provided as is, without warranty; use at your own risk.

## License

MIT — see [LICENSE](LICENSE).
