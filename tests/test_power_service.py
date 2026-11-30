from importlib.machinery import SourceFileLoader
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

# Dynamically import SleepTimer module from Contents/MacOS/SleepTimer
ROOT = Path(__file__).resolve().parent.parent
SRC_PATH = ROOT / "Contents" / "MacOS" / "SleepTimer"
loader = SourceFileLoader("SleepTimerModule", str(SRC_PATH))
spec = importlib.util.spec_from_file_location("SleepTimerModule", str(SRC_PATH), loader=loader)
sleeptimer = importlib.util.module_from_spec(spec)
loader.exec_module(sleeptimer)

PowerService = sleeptimer.PowerService
MacPowerService = sleeptimer.MacPowerService


class DummyPowerService(PowerService):
    def __init__(self):
        self.notifications = []
        self.hibernated = False

    def notify(self, message: str, sound: str = "Purr"):
        self.notifications.append((message, sound))

    def lock_and_hibernate(self):
        self.hibernated = True


class TestPowerService(unittest.TestCase):
    def test_custom_power_service_implementation(self):
        service = DummyPowerService()
        service.notify("Going to sleep", "Basso")
        self.assertEqual(len(service.notifications), 1)
        self.assertEqual(service.notifications[0], ("Going to sleep", "Basso"))

        service.lock_and_hibernate()
        self.assertTrue(service.hibernated)

    def test_mac_power_service_notify_uses_native_notification_center(self):
        service = MacPowerService()
        foundation = types.ModuleType("Foundation")
        foundation.NSUserNotification = MagicMock()
        foundation.NSUserNotificationCenter = MagicMock()
        notification = MagicMock()
        foundation.NSUserNotification.alloc.return_value.init.return_value = notification
        center = foundation.NSUserNotificationCenter.defaultUserNotificationCenter.return_value

        with patch.dict(sys.modules, {"Foundation": foundation}):
            service.notify("Test Message", "Purr")

        notification.setTitle_.assert_called_once_with("Sleep Timer 😴")
        notification.setInformativeText_.assert_called_once_with("Test Message")
        notification.setSoundName_.assert_called_once_with("Purr")
        center.deliverNotification_.assert_called_once_with(notification)

    @patch("time.sleep")
    @patch("subprocess.run")
    def test_mac_power_service_lock_and_hibernate_success(self, mock_run, mock_sleep):
        service = MacPowerService()
        service.lock_and_hibernate()
        self.assertTrue(mock_run.called)
        # Should call lock, sleep mode 25, and sleepnow
        self.assertGreaterEqual(mock_run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
