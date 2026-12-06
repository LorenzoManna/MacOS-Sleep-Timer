import sys
import os
import signal
import time
import rumps
from Foundation import NSRunLoop, NSRunLoopCommonModes

class TimerBar(rumps.App):
    def __init__(self, remaining, parent_pid=None):
        super().__init__("00:00:00 😴", quit_button=None)
        self.end_time = time.time() + remaining
        self.parent_pid = parent_pid

        self.menu = [
            rumps.MenuItem("Show Sleep Timer App", callback=self.show_app),
            None,  # Separator line
            rumps.MenuItem("Stop Timer", callback=self.stop_timer)
        ]

        self.timer = rumps.Timer(self.tick, 1)
        self.timer.start()

        # Add NSTimer to NSRunLoopCommonModes so it updates even while dropdown menu is active
        if hasattr(self.timer, '_nstimer') and self.timer._nstimer:
            NSRunLoop.currentRunLoop().addTimer_forMode_(self.timer._nstimer, NSRunLoopCommonModes)

        # Trigger immediate tick update
        self.tick(None)

    def tick(self, sender):
        if sender is not None and self.parent_pid:
            try:
                os.kill(int(self.parent_pid), 0)
            except ProcessLookupError:
                rumps.quit_application()
                return
            except OSError:
                pass

        remaining = max(0, int(round(self.end_time - time.time())))
        if remaining <= 0:
            rumps.quit_application()
            return
        
        self.title = f"{remaining//3600:02d}:{(remaining%3600)//60:02d}:{remaining%60:02d} 😴"

    def show_app(self, sender):
        if self.parent_pid:
            try:
                os.kill(int(self.parent_pid), signal.SIGUSR1)
            except ProcessLookupError:
                rumps.quit_application()
            except Exception as e:
                print("Error signaling show app:", e)

    def stop_timer(self, sender):
        if self.parent_pid:
            try:
                os.kill(int(self.parent_pid), signal.SIGUSR2)
            except Exception as e:
                print("Error signaling stop timer:", e)
        rumps.quit_application()

def run_menubar(remaining=1800, parent_pid=None):
    try:
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    except Exception:
        pass
    app = TimerBar(remaining, parent_pid)
    app.run()


if __name__ == '__main__':
    remaining = int(sys.argv[1]) if len(sys.argv) > 1 else 1800
    parent_pid = int(sys.argv[2]) if len(sys.argv) > 2 else None
    run_menubar(remaining, parent_pid)

