from importlib.machinery import SourceFileLoader
import importlib.util
import os
import signal
import tkinter as tk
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

SleepTimerAppController = sleeptimer.SleepTimerAppController
PowerService = sleeptimer.PowerService


class MockPowerService(PowerService):
    def __init__(self):
        self.notifications = []
        self.hibernated = False

    def notify(self, message: str, sound: str = "Purr"):
        self.notifications.append((message, sound))

    def lock_and_hibernate(self):
        self.hibernated = True


class TestSleepTimerAppController(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
            self.root.withdraw()  # Hide GUI window during tests
        except Exception as e:
            self.skipTest(f"Tkinter display not available: {e}")

        self.power_service = MockPowerService()
        self.controller = SleepTimerAppController(self.root, power_service=self.power_service)

    def tearDown(self):
        if hasattr(self, "controller"):
            try:
                self.controller.shutdown()
            except Exception:
                pass
        if hasattr(self, "root"):
            try:
                self.root.destroy()
            except Exception:
                pass

    def test_preset_clicks(self):
        self.controller.on_preset_click("15m")
        self.assertEqual(self.controller.view.mins_var.get(), "15")
        self.assertEqual(self.controller.view.hours_var.get(), "00")
        self.assertEqual(self.controller.view.secs_var.get(), "00")

        self.controller.on_preset_click("1h")
        self.assertEqual(self.controller.view.hours_var.get(), "01")
        self.assertEqual(self.controller.view.mins_var.get(), "00")
        self.assertEqual(self.controller.view.secs_var.get(), "00")

        self.controller.on_preset_click("2h")
        self.assertEqual(self.controller.view.hours_var.get(), "02")
        self.assertEqual(self.controller.view.mins_var.get(), "00")
        self.assertEqual(self.controller.view.secs_var.get(), "00")

    def test_start_with_zero_seconds_fails_validation(self):
        self.controller.view.hours_var.set("0")
        self.controller.view.mins_var.set("0")
        self.controller.view.secs_var.set("0")

        self.controller.start()
        self.assertFalse(self.controller.model.is_running)
        self.assertEqual(self.controller.view.status_var.get(), "Set duration in hours, mins or secs")

    @patch("subprocess.Popen")
    def test_start_and_stop_lifecycle(self, mock_popen):
        mock_process = MagicMock()
        mock_popen.return_value = mock_process

        self.controller.view.mins_var.set("15")
        self.controller.start()

        self.assertTrue(self.controller.model.is_running)
        self.assertEqual(self.controller.model.total_seconds, 900)
        self.assertEqual(self.controller.view.start_btn.text, "Stop Timer")

        self.controller.stop()
        self.assertFalse(self.controller.model.is_running)
        self.assertEqual(self.controller.view.start_btn.text, "Start Timer")
        mock_process.terminate.assert_called_once()

    @patch("subprocess.Popen")
    def test_start_lifecycle_frozen_bundle(self, mock_popen):
        mock_process = MagicMock()
        mock_popen.return_value = mock_process

        with patch("sys.frozen", True, create=True):
            self.controller.view.mins_var.set("15")
            self.controller.start()
            args, kwargs = mock_popen.call_args
            self.assertEqual(args[0][1], "--menubar")
            self.assertEqual(args[0][2], "900")
            self.controller.stop()

    def test_toggle(self):
        with patch.object(self.controller, "start") as mock_start, \
             patch.object(self.controller, "stop") as mock_stop:
            self.controller.model.is_running = False
            self.controller.toggle()
            mock_start.assert_called_once()

            self.controller.model.is_running = True
            self.controller.toggle()
            mock_stop.assert_called_once()

    def test_fire_invokes_power_service(self):
        with patch("time.sleep"):
            self.controller._fire()
            self.assertTrue(self.power_service.hibernated)
            self.assertEqual(len(self.power_service.notifications), 1)

    @patch("subprocess.Popen")
    def test_sub_minute_notification_sends_exact_seconds(self, mock_popen):
        mock_popen.return_value = MagicMock()
        self.controller.view.hours_var.set("00")
        self.controller.view.mins_var.set("00")
        self.controller.view.secs_var.set("20")

        with patch("time.time", return_value=1000.0):
            self.controller.start()

        self.assertEqual(
            self.power_service.notifications,
            [("20 seconds until sleep!", "Purr")],
        )
        self.controller.stop()

    def test_no_worker_thread_or_keepalive_polling(self):
        self.assertFalse(hasattr(self.controller, "_thread"))
        self.assertFalse(hasattr(self.controller, "_stop_evt"))
        self.assertFalse(hasattr(self.controller, "_signal_keepalive"))
        self.assertIsNone(self.controller._tick_after_id)
        self.assertIsNone(self.controller._idle_after_id)

    @patch("subprocess.Popen")
    def test_timer_step_notifications_and_expiration(self, mock_popen):
        mock_popen.return_value = MagicMock()
        self.controller.view.hours_var.set("00")
        self.controller.view.mins_var.set("10")
        self.controller.view.secs_var.set("00")

        with patch("time.time", return_value=1000.0):
            self.controller.start()
        self.assertEqual(self.power_service.notifications, [])

        with patch("time.time", return_value=1300.0):
            self.controller._timer_step()
        self.assertEqual(
            self.power_service.notifications,
            [("5 minutes until sleep.", "Purr")],
        )

        with patch("time.time", return_value=1540.0):
            self.controller._timer_step()
        self.assertEqual(
            self.power_service.notifications,
            [
                ("5 minutes until sleep.", "Purr"),
                ("1 minute until sleep!", "Basso"),
            ],
        )

        with patch("time.time", return_value=1600.0), patch("time.sleep"):
            self.controller._timer_step()
        self.assertTrue(self.power_service.hibernated)
        self.assertEqual(
            self.power_service.notifications[-1],
            ("Locking screen and hibernating now.", "Basso"),
        )

    @patch("subprocess.Popen")
    def test_hidden_window_skips_redraws_and_bring_to_front_redraws(self, mock_popen):
        mock_popen.return_value = MagicMock()
        self.controller.view.mins_var.set("15")
        self.controller.start()
        self.assertTrue(self.controller._is_hidden)

        with patch.object(self.controller.view, "draw_progress_ring") as mock_draw:
            self.controller._timer_step()
            mock_draw.assert_not_called()

            self.controller.bring_to_front()
            self.assertFalse(self.controller._is_hidden)
            mock_draw.assert_called_once()

        self.controller.stop()

    @patch("subprocess.Popen")
    def test_posix_sigusr1_and_sigusr2_via_wakeup_pipe(self, mock_popen):
        mock_popen.return_value = MagicMock()
        self.assertTrue(self.controller._use_filehandler)
        self.controller.view.mins_var.set("15")
        self.controller.start()

        with patch.object(self.controller, "bring_to_front") as mock_bring:
            os.kill(os.getpid(), signal.SIGUSR1)
            self.root.update()
            mock_bring.assert_called_once()

        with patch.object(self.controller, "stop") as mock_stop:
            os.kill(os.getpid(), signal.SIGUSR2)
            self.root.update()
            mock_stop.assert_called_once()

        self.controller.stop()

    @patch("subprocess.Popen")
    def test_sigterm_triggers_clean_shutdown(self, mock_popen):
        mock_proc = MagicMock()
        mock_popen.return_value = mock_proc
        self.assertTrue(self.controller._use_filehandler)
        self.controller.view.mins_var.set("15")
        self.controller.start()

        os.kill(os.getpid(), signal.SIGTERM)
        self.root.update()

        self.assertTrue(self.controller._shutting_down)
        self.assertFalse(self.controller.model.is_running)
        mock_proc.terminate.assert_called_once()
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()

    @patch("subprocess.Popen")
    def test_signal_fallback_mode_queues_and_drains_without_tk_in_handler(self, mock_popen):
        mock_popen.return_value = MagicMock()
        self.controller._cleanup_signals()

        with patch("os.pipe", side_effect=OSError("pipe unavailable")):
            self.controller._setup_signals()

        self.assertFalse(self.controller._use_filehandler)
        self.controller.view.mins_var.set("15")
        self.controller.start()

        with patch.object(self.controller.root, "after") as mock_after:
            self.controller._record_signal(signal.SIGUSR1, None)
            mock_after.assert_not_called()

        self.assertIn(signal.SIGUSR1, self.controller._pending_signals)

        with patch.object(self.controller, "bring_to_front") as mock_bring:
            self.controller._timer_step()
            mock_bring.assert_called_once()
        self.assertEqual(len(self.controller._pending_signals), 0)

        self.controller.stop()

    def test_cleanup_signals_idempotent_and_closes_fds(self):
        r_fd = self.controller._sig_read_fd
        w_fd = self.controller._sig_write_fd
        self.assertIsInstance(r_fd, int)
        self.assertIsInstance(w_fd, int)

        self.controller._cleanup_signals()
        self.controller._cleanup_signals()

        self.assertIsNone(self.controller._sig_read_fd)
        self.assertIsNone(self.controller._sig_write_fd)
        self.assertEqual(self.controller._prev_signal_handlers, {})
        with self.assertRaises(OSError):
            os.fstat(r_fd)
        with self.assertRaises(OSError):
            os.fstat(w_fd)

    def test_idle_hidden_timeout_and_cancel_on_bring_to_front(self):
        self.controller.model.is_running = False
        self.controller._hide_window()
        self.assertTrue(self.controller._is_hidden)
        self.assertIsNotNone(self.controller._idle_after_id)

        self.controller.bring_to_front()
        self.assertFalse(self.controller._is_hidden)
        self.assertIsNone(self.controller._idle_after_id)

        self.controller._hide_window()
        with patch.object(self.controller, "shutdown") as mock_shutdown:
            self.controller._on_idle_hidden_timeout()
            mock_shutdown.assert_called_once()

    @patch("subprocess.Popen")
    def test_unexpected_bar_process_exit_restores_window(self, mock_popen):
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        self.controller.view.mins_var.set("15")
        self.controller.start()
        self.assertTrue(self.controller._is_hidden)

        mock_proc.poll.return_value = 1
        with patch.object(self.controller, "bring_to_front", wraps=self.controller.bring_to_front) as mock_bring:
            self.controller._timer_step()
            mock_bring.assert_called_once()
        self.assertFalse(self.controller._is_hidden)
        self.assertIsNone(self.controller._bar_process)
        self.controller.stop()

    @patch("subprocess.Popen")
    def test_clean_bar_process_exit_restores_window_after_two_ticks(self, mock_popen):
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        self.controller.view.mins_var.set("15")
        self.controller.start()
        self.assertTrue(self.controller._is_hidden)

        mock_proc.poll.return_value = 0
        self.controller._timer_step()
        self.assertTrue(self.controller._is_hidden)
        self.assertEqual(self.controller._bar_exited_ticks, 1)

        self.controller._timer_step()
        self.assertFalse(self.controller._is_hidden)
        self.assertIsNone(self.controller._bar_process)
        self.controller.stop()

    @patch("subprocess.Popen", side_effect=OSError("spawn failed"))
    def test_start_keeps_window_visible_if_menubar_spawn_fails(self, mock_popen):
        self.controller.view.mins_var.set("15")
        with patch.object(self.controller.root, "withdraw") as mock_withdraw:
            self.controller.start()
            mock_withdraw.assert_not_called()

        self.assertTrue(self.controller.model.is_running)
        self.assertIsNone(self.controller._bar_process)
        self.assertFalse(self.controller._is_hidden)
        self.controller.stop()

    def test_fire_uses_update_idletasks_not_nested_update(self):
        with patch.object(self.controller.root, "update") as mock_update, \
             patch.object(self.controller.root, "update_idletasks") as mock_idle, \
             patch("time.sleep"):
            self.controller._fire()
            mock_idle.assert_called_once()
            mock_update.assert_not_called()

    def test_empty_entry_resets_to_zero_on_focus_out(self):
        self.controller.view.mins_var.set("")
        self.controller.view._on_entry_focus_out(self.controller.view.mins_var)
        self.assertEqual(self.controller.view.mins_var.get(), "00")

    def test_entry_digit_sanitization_and_capping(self):
        self.controller.view.hours_var.set("123")
        self.assertEqual(self.controller.view.hours_var.get(), "12")

        self.controller.view.hours_var.set("abc")
        self.assertEqual(self.controller.view.hours_var.get(), "")

    def test_auto_advance_focus_on_two_digits(self):
        # Simulate user focus on hours entry box
        hours_box = self.controller.view.entry_boxes[0]
        mins_box = self.controller.view.entry_boxes[1]
        with patch.object(self.controller.root, "focus_get", return_value=hours_box), \
             patch.object(mins_box, "focus_set") as mock_focus_set:
            self.controller.view.hours_var.set("12")
            mock_focus_set.assert_called_once()

    def test_on_close_window_running_withdraws(self):
        self.controller.model.is_running = True
        with patch.object(self.controller.root, "withdraw") as mock_withdraw:
            self.controller.on_close_window()
            mock_withdraw.assert_called_once()

    def test_on_close_window_stopped_cancels(self):
        self.controller.model.is_running = False
        with patch.object(self.controller, "cancel") as mock_cancel:
            self.controller.on_close_window()
            mock_cancel.assert_called_once()


if __name__ == "__main__":
    unittest.main()
