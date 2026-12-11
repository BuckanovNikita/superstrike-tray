#!/usr/bin/env python3
"""superstrike-tray — tray icon, settings window and low-battery notifications
for the Logitech G PRO X2 SUPERSTRIKE.

Battery comes from the kernel (/sys/class/power_supply/hidpp_battery_*);
haptics / actuation go through superstrike-hits.py (HID++ feature 0x1B0C);
DPI switches between the onboard profile's presets (features 0x2202 / 0x8100).
Polling rate (feature 0x8061) can only be set with the mouse in host mode, so
the chosen rate is saved and re-applied whenever the mouse comes back.
"""
import glob
import importlib.util
import json
import os
import sys
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AppIndicator3", "0.1")
gi.require_version("Notify", "0.7")
from gi.repository import AppIndicator3, Gio, GLib, Gtk, Notify  # noqa: E402

APP_ID = "io.github.superstrike.Tray"
HERE = os.path.dirname(os.path.realpath(__file__))
ICON_DIR = os.path.join(GLib.get_user_cache_dir(), "superstrike-tray", "icons")
POLL_SECONDS = 30
LOW_THRESHOLDS = (20, 10, 5)  # notify once each time the charge drops to these
MODEL_MATCH = "SUPERSTRIKE"
FEAT_DPI, FEAT_ONBOARD = 0x2202, 0x8100  # extended adjustable DPI, onboard profiles
FEAT_RATE = 0x8061                       # extended adjustable report rate
RATES_HZ = (125, 250, 500, 1000, 2000, 4000, 8000)  # by HID++ rate index
MODE_ONBOARD, MODE_HOST = 1, 2
CONFIG = os.path.join(GLib.get_user_config_dir(), "superstrike-tray.json")


def load_config():
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(cfg, f, indent=2)

_spec = importlib.util.spec_from_file_location(
    "superstrike_hits", os.path.join(HERE, "superstrike-hits.py"))
hits = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hits)


# ---------------------------------------------------------------- battery ---

def read_battery():
    """Return the battery, connection state and kernel device path, or None."""
    for d in sorted(glob.glob("/sys/class/power_supply/hidpp_battery_*")):
        try:
            with open(os.path.join(d, "uevent")) as f:
                kv = dict(line.strip().split("=", 1) for line in f if "=" in line)
        except OSError:
            continue
        if MODEL_MATCH not in kv.get("POWER_SUPPLY_MODEL_NAME", "").upper():
            continue
        try:
            cap = int(kv["POWER_SUPPLY_CAPACITY"])
        except (KeyError, ValueError):
            cap = None
        return {"capacity": cap, "device": os.path.realpath(d),
                "status": kv.get("POWER_SUPPLY_STATUS", "Unknown"),
                "online": kv.get("POWER_SUPPLY_ONLINE", "1") == "1"}
    return None


# ------------------------------------------------------------------- icon ---

def icon_for(bat):
    """Write (once) and return the icon name for this battery state."""
    if not bat or not bat["online"] or bat["capacity"] is None:
        name, pct, color, charging, off = "superstrike-off", 0, "#888888", False, True
    else:
        pct = max(0, min(100, bat["capacity"]))
        charging = bat["status"] in ("Charging", "Full")
        color = "#4caf50" if charging else (
            "#e53935" if pct <= 10 else "#ffb300" if pct <= 20 else "#e8e8e8")
        name, off = f"superstrike-{pct}{'-c' if charging else ''}", False
    path = os.path.join(ICON_DIR, name + ".svg")
    if not os.path.exists(path):
        os.makedirs(ICON_DIR, exist_ok=True)
        outline = "#888888" if off else "#e8e8e8"
        inner_h = 50 * pct / 100.0  # body interior spans y=7..57
        fill = "" if off else (
            f'<rect x="0" y="{57 - inner_h:.1f}" width="64" height="{inner_h:.1f}" '
            f'fill="{color}" clip-path="url(#b)"/>')
        bolt = ('<path d="M35 14 L22 35 H31 L28 50 L42 28 H33 Z" fill="#ffffff" '
                'stroke="#1b5e20" stroke-width="1.5"/>') if charging else ""
        wheel = "" if charging else (
            f'<line x1="32" y1="12" x2="32" y2="22" stroke="{outline}" '
            'stroke-width="4" stroke-linecap="round"/>')
        svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
<defs><clipPath id="b"><rect x="17" y="7" width="30" height="50" rx="13"/></clipPath></defs>
{fill}
<rect x="15" y="5" width="34" height="54" rx="15" fill="none" stroke="{outline}" stroke-width="4"{' stroke-dasharray="6 5"' if off else ''}/>
{wheel}{bolt}
</svg>
'''
        with open(path, "w") as f:
            f.write(svg)
    return name


# ----------------------------------------------------------------- device ---

_dev_lock = threading.Lock()


def _with_device(fn):
    with _dev_lock:
        try:
            dev, idx, fidx = hits.find_device()
        except SystemExit:
            raise RuntimeError("Mouse not found (asleep, off, or no hidraw access)")
        try:
            return fn(dev, idx, fidx)
        except hits.HidppError as e:
            raise RuntimeError(f"Mouse did not answer: {e}")
        finally:
            dev.close()


def _dpi_info(dev, idx):
    """DPI presets of the onboard profile, or None if the mouse can't tell us.

    Returns {'presets': [dpi, ...], 'index': int, 'current': dpi}.
    """
    try:
        d = dev.get_feature_index(idx, FEAT_DPI)
        o = dev.get_feature_index(idx, FEAT_ONBOARD)
        if not d or not o:
            return None
        body = dev.request(idx, d, 3, bytes([0, 0, 0]))  # getSensorDpiList
        presets = []
        for i in range(2, len(body) - 1, 2):
            v = int.from_bytes(body[i:i + 2], "big")
            if not v:
                break
            presets.append(v)
        if not presets:
            return None
        return {"presets": presets,
                "index": dev.request(idx, o, 11)[0],                 # getCurrentDpiIndex
                "current": int.from_bytes(                           # getSensorDpiParameters
                    dev.request(idx, d, 5, bytes([0]))[1:3], "big")}
    except hits.HidppError:
        return None


def _rate_info(dev, idx):
    """Polling rate state, or None if the mouse can't tell us.

    Returns {'rates': [rate index, ...], 'current': rate index, 'host': bool}.
    """
    try:
        r = dev.get_feature_index(idx, FEAT_RATE)
        o = dev.get_feature_index(idx, FEAT_ONBOARD)
        if not r or not o:
            return None
        conn = bytes([0 if idx == 0xFF else 1])  # wired / wireless
        mask = int.from_bytes(dev.request(idx, r, 1, conn)[:2], "big")  # getReportRateList
        rates = [i for i in range(len(RATES_HZ)) if mask >> i & 1]
        if not rates:
            return None
        return {"rates": rates,
                "current": dev.request(idx, r, 2, conn)[0],              # getActualReportRate
                "host": dev.request(idx, o, 2)[0] == MODE_HOST}          # getOnboardMode
    except hits.HidppError:
        return None


def _set_rate(dev, idx, rate):
    """rate index -> host mode + that rate; None -> back to the onboard profile."""
    r = dev.get_feature_index(idx, FEAT_RATE)
    o = dev.get_feature_index(idx, FEAT_ONBOARD)
    if not r or not o:
        raise RuntimeError("Mouse has no adjustable polling rate")
    if rate is None:
        dev.request(idx, o, 1, bytes([MODE_ONBOARD]))  # setOnboardMode
    else:
        dev.request(idx, o, 1, bytes([MODE_HOST]))
        dev.request(idx, r, 3, bytes([rate]))          # setReportRate


def device_set_rate(rate):
    def go(dev, idx, fidx):
        _set_rate(dev, idx, rate)
        return {"rate": _rate_info(dev, idx), "dpi": _dpi_info(dev, idx)}
    return _with_device(go)


def device_reapply_rate(rate):
    """Put the saved rate back if the mouse dropped it (e.g. after a power cycle)."""
    def go(dev, idx, fidx):
        info = _rate_info(dev, idx)
        if info and rate in info["rates"] and (not info["host"] or info["current"] != rate):
            _set_rate(dev, idx, rate)
            return True
        return False
    return _with_device(go)


def device_set_dpi(index):
    def go(dev, idx, fidx):
        o = dev.get_feature_index(idx, FEAT_ONBOARD)
        if not o:
            raise RuntimeError("Mouse has no onboard profiles")
        dev.request(idx, o, 12, bytes([index]))  # setCurrentDpiIndex
        info = _dpi_info(dev, idx)
        if not info:
            raise RuntimeError("DPI changed, but reading it back failed")
        return info
    return _with_device(go)


def device_read():
    def go(dev, idx, fidx):
        out = {"dpi": _dpi_info(dev, idx), "rate": _rate_info(dev, idx)}
        for btn, key in ((0, "left"), (1, "right")):
            b = hits.read_btn(dev, idx, fidx, btn)
            out[key] = {"actuation": hits.act_raw_to_level(b[1]),
                        "haptics": hits.hap_raw_to_level(b[3])}
        return out
    return _with_device(go)


def device_write(wanted):
    def go(dev, idx, fidx):
        out = {}
        for btn, key in ((0, "left"), (1, "right")):
            w = wanted[key]
            b = hits.read_btn(dev, idx, fidx, btn)
            act, hap = hits.act_level_to_raw(w["actuation"]), hits.hap_level_to_raw(w["haptics"])
            if (b[1], b[3]) != (act, hap):
                b = hits.set_button(dev, idx, fidx, btn, act, hap)
            out[key] = {"actuation": hits.act_raw_to_level(b[1]),
                        "haptics": hits.hap_raw_to_level(b[3])}
        return out
    return _with_device(go)


def run_async(work, done):
    """Run work() in a thread, then done(result, error) on the GTK main loop."""
    def target():
        try:
            res, err = work(), None
        except Exception as e:  # noqa: BLE001 - surfaced in the UI
            res, err = None, str(e)
        GLib.idle_add(lambda: done(res, err) and False)
    threading.Thread(target=target, daemon=True).start()


# ----------------------------------------------------------------- window ---

class SettingsWindow(Gtk.ApplicationWindow):
    ROWS = (("haptics", "Click haptics", hits.HAP_MIN, hits.HAP_MAX),
            ("actuation", "Actuation point", hits.ACT_MIN, hits.ACT_MAX))

    def __init__(self, app):
        super().__init__(application=app, title="PRO X2 SUPERSTRIKE")
        self.set_default_size(520, -1)
        self.set_resizable(False)  # fixed size => floats on tiling compositors
        self.set_border_width(18)
        self.set_icon_name("input-mouse")
        self._loading = False
        self._apply_timer = 0
        self.scales = {}

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.add(box)

        self.battery_label = Gtk.Label(xalign=0)
        box.pack_start(self.battery_label, False, False, 0)
        box.pack_start(Gtk.Separator(), False, False, 0)

        grid = Gtk.Grid(column_spacing=18, row_spacing=10)
        box.pack_start(grid, False, False, 0)
        for col, text in ((1, "Left button"), (2, "Right button")):
            lab = Gtk.Label()
            lab.set_markup(f"<b>{text}</b>")
            grid.attach(lab, col, 0, 1, 1)
        for row, (key, text, lo, hi) in enumerate(self.ROWS, start=1):
            grid.attach(Gtk.Label(label=f"{text}\n{lo}–{hi}", xalign=0), 0, row, 1, 1)
            for col, side in ((1, "left"), (2, "right")):
                s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 1)
                s.set_digits(0)
                s.set_hexpand(True)
                s.set_size_request(170, -1)
                for v in range(lo, hi + 1):
                    s.add_mark(v, Gtk.PositionType.BOTTOM, None)
                s.connect("value-changed", self._on_scale, side, key)
                grid.attach(s, col, row, 1, 1)
                self.scales[(side, key)] = s

        self.link = Gtk.CheckButton(label="Same settings for both buttons")
        self.link.connect("toggled", self._on_link)
        box.pack_start(self.link, False, False, 0)

        box.pack_start(Gtk.Separator(), False, False, 0)
        sensor = Gtk.Grid(column_spacing=18, row_spacing=10)
        box.pack_start(sensor, False, False, 0)
        sensor.attach(Gtk.Label(label="DPI", xalign=0), 0, 0, 1, 1)
        self.dpi_box = Gtk.Box()
        self.dpi_box.get_style_context().add_class("linked")
        sensor.attach(self.dpi_box, 1, 0, 1, 1)
        self.dpi_note = Gtk.Label(xalign=0)
        sensor.attach(self.dpi_note, 2, 0, 1, 1)
        self.dpi_buttons = []
        self.dpi_presets = None

        sensor.attach(Gtk.Label(label="Polling rate\nHz", xalign=0), 0, 1, 1, 1)
        self.rate_box = Gtk.Box()
        self.rate_box.get_style_context().add_class("linked")
        sensor.attach(self.rate_box, 1, 1, 2, 1)
        self.rate_buttons = {}
        self.rate_list = None

        # only shown while the mouse is in host mode
        self.host_row = Gtk.Box(spacing=10)
        self.host_row.set_no_show_all(True)
        box.pack_start(self.host_row, False, False, 0)
        note = Gtk.Label(xalign=0)
        note.set_markup("<small>Host mode: the onboard profile is paused. The rate is\n"
                        "re-applied when the mouse reconnects.</small>")
        note.show()
        self.host_row.pack_start(note, True, True, 0)
        back = Gtk.Button(label="Back to onboard profile")
        back.connect("clicked", lambda *_: self._set_rate(None))
        back.show()
        self.host_row.pack_end(back, False, False, 0)

        bottom = Gtk.Box(spacing=10)
        box.pack_start(bottom, False, False, 0)
        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        bottom.pack_start(self.status, True, True, 0)
        reload_btn = Gtk.Button(label="Reload from mouse")
        reload_btn.connect("clicked", lambda *_: self.reload())
        bottom.pack_end(reload_btn, False, False, 0)

        self.connect("delete-event", lambda *_: self.hide() or True)
        self._set_sensitive(False)

    def _set_sensitive(self, on):
        for s in self.scales.values():
            s.set_sensitive(on)
        self.link.set_sensitive(on)
        if not on:
            self.dpi_box.set_sensitive(False)
            self.rate_box.set_sensitive(False)

    def _show_rate(self, info):
        """Rebuild the rate buttons if needed and mark the active one."""
        rates = info["rates"] if info else []
        if rates != self.rate_list:
            for b in self.rate_buttons.values():
                self.rate_box.remove(b)
            self.rate_buttons, group = {}, None
            for r in rates:
                b = Gtk.RadioButton.new_with_label_from_widget(group, str(RATES_HZ[r]))
                b.set_mode(False)
                b.connect("toggled", self._on_rate, r)
                self.rate_box.pack_start(b, False, False, 0)
                self.rate_buttons[r] = b
                group = group or b
            self.rate_list = rates
            self.rate_box.show_all()
        self.rate_box.set_sensitive(bool(info))
        self.host_row.set_visible(bool(info and info["host"]))
        if info and info["current"] in self.rate_buttons:
            self._loading = True
            self.rate_buttons[info["current"]].set_active(True)
            self._loading = False

    def _on_rate(self, button, rate):
        if not self._loading and button.get_active():
            self._set_rate(rate)

    def _set_rate(self, rate):
        self.status.set_text("Applying…")

        def done(res, err):
            if err:
                self.status.set_text(err)
                self.reload()
                return
            cfg = load_config()
            if rate is None:
                cfg.pop("report_rate", None)
            else:
                cfg["report_rate"] = rate
            save_config(cfg)
            self._show_rate(res["rate"])
            self._show_dpi(res["dpi"])
            self.status.set_text("Applied")
        run_async(lambda: device_set_rate(rate), done)

    def _show_dpi(self, info):
        """Rebuild the preset buttons if needed and mark the active one."""
        presets = info["presets"] if info else []
        if presets != self.dpi_presets:
            for b in self.dpi_buttons:
                self.dpi_box.remove(b)
            self.dpi_buttons, group = [], None
            for i, dpi in enumerate(presets):
                b = Gtk.RadioButton.new_with_label_from_widget(group, str(dpi))
                b.set_mode(False)  # draw as a toggle button
                b.connect("toggled", self._on_dpi, i)
                self.dpi_box.pack_start(b, False, False, 0)
                self.dpi_buttons.append(b)
                group = group or b
            self.dpi_presets = presets
            self.dpi_box.show_all()
        if not info:
            self.dpi_note.set_text("not available")
            return
        self._loading = True
        if info["index"] < len(self.dpi_buttons):
            self.dpi_buttons[info["index"]].set_active(True)
        self._loading = False
        self.dpi_box.set_sensitive(True)
        if info["index"] >= len(presets) or presets[info["index"]] != info["current"]:
            self.dpi_note.set_text(f"mouse reports {info['current']}")
        else:
            self.dpi_note.set_text("")

    def _on_dpi(self, button, index):
        if self._loading or not button.get_active():
            return
        self.status.set_text("Applying…")

        def done(info, err):
            if err:
                self.status.set_text(err)
                return
            self._show_dpi(info)
            self.status.set_text("Applied")
        run_async(lambda: device_set_dpi(index), done)

    def set_battery(self, text):
        self.battery_label.set_markup(f"<big>{GLib.markup_escape_text(text)}</big>")

    def _values(self):
        return {side: {key: int(round(self.scales[(side, key)].get_value()))
                       for key, *_ in self.ROWS} for side in ("left", "right")}

    def _show(self, vals, link=None):
        self._loading = True
        for (side, key), s in self.scales.items():
            s.set_value(vals[side][key])
        if link is not None:
            self.link.set_active(link)
        self._loading = False

    def reload(self):
        self.status.set_text("Reading mouse…")
        self._set_sensitive(False)

        def done(vals, err):
            if err:
                self.status.set_text(err)
                return
            self._show(vals, link=vals["left"] == vals["right"])
            self._set_sensitive(True)
            self._show_dpi(vals["dpi"])
            self._show_rate(vals["rate"])
            self.status.set_text("")
        run_async(device_read, done)

    def _on_link(self, _btn):
        if self._loading or not self.link.get_active():
            return
        vals = self._values()
        vals["right"] = dict(vals["left"])
        self._show(vals)
        self._schedule_apply()

    def _on_scale(self, scale, side, key):
        if self._loading:
            return
        v = round(scale.get_value())
        if scale.get_value() != v:
            scale.set_value(v)  # snap; re-enters with the rounded value
            return
        if self.link.get_active():
            other = self.scales[("right" if side == "left" else "left", key)]
            self._loading = True
            other.set_value(v)
            self._loading = False
        self._schedule_apply()

    def _schedule_apply(self):
        if self._apply_timer:
            GLib.source_remove(self._apply_timer)
        self._apply_timer = GLib.timeout_add(250, self._apply)

    def _apply(self):
        self._apply_timer = 0
        wanted = self._values()
        self.status.set_text("Applying…")

        def done(vals, err):
            if err:
                self.status.set_text(err)
            elif vals != self._values():
                pass  # user moved a slider meanwhile; a newer apply is pending
            else:
                self.status.set_text("Applied")
        run_async(lambda: device_write(wanted), done)
        return False


# -------------------------------------------------------------------- app ---

class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.add_main_option("hidden", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Start in the tray without opening the window", None)
        self.window = None
        self.indicator = None
        self.notified = None  # lowest threshold already announced
        self.notification = None
        self.online_device = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        Notify.init("SUPERSTRIKE")
        self.indicator = AppIndicator3.Indicator.new(
            "superstrike-tray", "input-mouse",
            AppIndicator3.IndicatorCategory.HARDWARE)
        os.makedirs(ICON_DIR, exist_ok=True)
        self.indicator.set_icon_theme_path(ICON_DIR)
        self.indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)

        menu = Gtk.Menu()
        self.menu_battery = Gtk.MenuItem(label="Battery: …")
        self.menu_battery.set_sensitive(False)
        menu.append(self.menu_battery)
        menu.append(Gtk.SeparatorMenuItem())
        item = Gtk.MenuItem(label="Settings…")
        item.connect("activate", lambda *_: self.show_window())
        menu.append(item)
        item = Gtk.MenuItem(label="Quit")
        item.connect("activate", lambda *_: self.quit())
        menu.append(item)
        menu.show_all()
        self.indicator.set_menu(menu)
        self.indicator.set_secondary_activate_target(menu.get_children()[2])

        self.hold()
        self.poll()
        GLib.timeout_add_seconds(POLL_SECONDS, self.poll)

    def do_command_line(self, cmdline):
        if not cmdline.get_options_dict().contains("hidden"):
            self.show_window()
        return 0

    def show_window(self):
        if self.window is None:
            self.window = SettingsWindow(self)
        self.window.set_battery(self.battery_text(read_battery()))
        self.window.show_all()
        self.window.present()
        self.window.reload()

    @staticmethod
    def battery_text(bat):
        if not bat:
            return "Mouse not connected"
        if bat["capacity"] is None:
            return "Battery: unknown"
        if not bat["online"]:
            return f"Mouse asleep or off (last seen {bat['capacity']}%)"
        extra = {"Charging": ", charging", "Full": ", full"}.get(bat["status"], "")
        return f"Battery: {bat['capacity']}%{extra}"

    def poll(self):
        bat = read_battery()
        text = self.battery_text(bat)
        self.menu_battery.set_label(text)
        self.indicator.set_title(f"SUPERSTRIKE — {text}")
        self.indicator.set_icon_full(icon_for(bat), text)
        if self.window is not None:
            self.window.set_battery(text)
        self.check_low(bat)
        # A receiver removed and reinserted between polls gets a new HID device path.
        device = bat["device"] if bat and bat["online"] else None
        if device and device != self.online_device:
            GLib.timeout_add_seconds(2, self.reapply_rate)  # let the link settle
        self.online_device = device
        return True

    def reapply_rate(self):
        """Mouse just (re)appeared: restore the saved host-mode polling rate."""
        rate = load_config().get("report_rate")
        if isinstance(rate, int):
            def done(changed, err):
                if changed and self.window is not None and self.window.get_visible():
                    self.window.reload()
            run_async(lambda: device_reapply_rate(rate), done)
        return False

    def check_low(self, bat):
        if not bat or bat["capacity"] is None or not bat["online"]:
            return
        cap = bat["capacity"]
        if bat["status"] in ("Charging", "Full") or cap > LOW_THRESHOLDS[0]:
            self.notified = None
            return
        hit = min(t for t in LOW_THRESHOLDS if cap <= t)
        if self.notified is not None and hit >= self.notified:
            return
        self.notified = hit
        critical = hit <= 10
        n = Notify.Notification.new(
            "Mouse battery critical" if critical else "Mouse battery low",
            f"PRO X2 SUPERSTRIKE is at {cap}%. Plug it in soon.",
            "battery-caution" if critical else "battery-low")
        n.set_urgency(Notify.Urgency.CRITICAL if critical else Notify.Urgency.NORMAL)
        try:
            n.show()
            self.notification = n
        except GLib.Error as e:
            print(f"notification failed: {e.message}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
