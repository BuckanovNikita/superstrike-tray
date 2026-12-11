#!/bin/sh
# Remove everything install.sh put in place.
set -eu

SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
RULE=/etc/udev/rules.d/42-logitech-superstrike.rules

rm -f "$HOME/.local/bin/superstrike-hits" "$HOME/.local/bin/superstrike-tray" \
      "$SHARE/applications/superstrike-tray.desktop" \
      "$CONFIG/autostart/superstrike-tray.desktop" \
      "$CONFIG/superstrike-tray.json"
rm -rf "$SHARE/superstrike-hits" "${XDG_CACHE_HOME:-$HOME/.cache}/superstrike-tray"

if [ -e "$RULE" ]; then
    echo "Removing udev rule (needs sudo)..."
    sudo rm -f "$RULE"
    sudo udevadm control --reload
fi
echo "Removed. A running tray instance keeps going until you quit it."
