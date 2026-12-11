"""Regression coverage for mouse sleep and fast receiver re-enumeration."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "superstrike_tray", Path(__file__).resolve().parents[1] / "superstrike-tray.py"
)
tray = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tray)


class PollingRateTest(unittest.TestCase):
    def test_start_wake_and_new_receiver_reschedule_the_saved_rate(self):
        app = Mock(window=None, online_device=None)
        before = {"capacity": 80, "status": "Discharging", "online": True, "device": "hid-first"}
        after = {**before, "device": "hid-second"}
        samples = [before, before, after, {**after, "online": False}, after, after]
        with (
            patch.object(tray, "read_battery", side_effect=samples),
            patch.object(tray, "icon_for"),
            patch.object(tray.GLib, "timeout_add_seconds") as schedule,
        ):
            for expected in [1, 1, 2, 2, 3, 3]:
                self.assertTrue(tray.App.poll(app))
                self.assertEqual(schedule.call_count, expected)
                schedule.assert_called_with(2, app.reapply_rate)
