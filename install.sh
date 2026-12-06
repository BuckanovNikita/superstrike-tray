#!/bin/sh
# Install superstrike-hits + superstrike-tray for the current user.
# Only the udev rule needs root (sudo will ask); pass --no-udev to skip it.
set -eu

SRC=$(cd "$(dirname "$0")" && pwd)
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
DEST="$SHARE/superstrike-hits"
BIN="$HOME/.local/bin"
RULE=42-logitech-superstrike.rules

mkdir -p "$DEST" "$BIN" "$SHARE/applications" "$CONFIG/autostart"
install -m755 "$SRC/superstrike-hits.py" "$SRC/superstrike-tray.py" "$DEST/"
install -m644 "$SRC/$RULE" "$SRC/PROTOCOL.md" "$SRC/LICENSE" "$DEST/"
ln -sf "$DEST/superstrike-hits.py" "$BIN/superstrike-hits"
ln -sf "$DEST/superstrike-tray.py" "$BIN/superstrike-tray"

desktop() { # $1 = file, $2 = name, $3 = extra args
    cat > "$1" <<END
[Desktop Entry]
Type=Application
Name=$2
Comment=Click haptics, actuation point and battery for the PRO X2 SUPERSTRIKE
Exec=$BIN/superstrike-tray$3
Icon=input-mouse
Terminal=false
Categories=Settings;HardwareSettings;
StartupNotify=false
END
}
desktop "$SHARE/applications/superstrike-tray.desktop" "SUPERSTRIKE Settings" ""
desktop "$CONFIG/autostart/superstrike-tray.desktop" "SUPERSTRIKE Tray" " --hidden"

if [ "${1:-}" != "--no-udev" ]; then
    echo "Installing udev rule (needs sudo)..."
    sudo install -m644 "$SRC/$RULE" "/etc/udev/rules.d/$RULE"
    sudo udevadm control --reload
    sudo udevadm trigger --subsystem-match=hidraw --action=change
fi

echo "Done. Start it now with: superstrike-tray --hidden"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: $BIN is not on your PATH." ;; esac
