"""Keep hearing the meeting while your Mac's sound is muted.

Muting the Mac's output makes meeting apps (Teams, at least) stop playing the call, so there
is nothing left to capture and the transcript goes quiet. A volume of zero sounds the same to
you, but the app keeps playing and Buddy keeps hearing it. With `listen.capture_when_muted`
(macOS), while a meeting is recorded Buddy swaps a muted output for an unmuted one at volume
zero, and when the meeting ends puts back the volume and the mute, unless you changed the
volume yourself in between.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Output:
    volume: int
    muted: bool


def read_output() -> Output | None:
    """The Mac's output volume and mute, or None when it cannot be read."""
    try:
        result = subprocess.run(
            ["osascript", "-e", "set s to get volume settings",
             "-e", "return (output volume of s as text) & \",\" & (output muted of s as text)"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        volume, muted = result.stdout.strip().split(",")
        return Output(int(volume), muted == "true")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def write_output(output: Output) -> bool:
    mute = "with" if output.muted else "without"
    try:
        result = subprocess.run(
            ["osascript", "-e", f"set volume output volume {output.volume}",
             "-e", f"set volume {mute} output muted"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


SILENT = Output(0, False)


class MuteKeeper:
    """While a meeting is recorded, turns a muted output into volume zero; restores it after."""

    def __init__(
        self,
        read: Callable[[], Output | None] = read_output,
        write: Callable[[Output], bool] = write_output,
        interval: float = 2.0,
        notify: Callable[[str], None] | None = None,
    ) -> None:
        self.read, self.write, self.interval = read, write, interval
        self.notify = notify or (lambda text: None)
        self.saved: Output | None = None  # what to put back at the end; None: nothing swapped
        self.swaps = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> None:
        """One look: a muted output becomes volume zero, unmuted."""
        current = self.read()
        if current is None or not current.muted:
            return
        if self.saved is None:
            self.saved = current
        if self.write(SILENT):
            self.swaps += 1
            if self.swaps == 1:
                self.notify("Your Mac was muted, which stops the meeting app's sound: set to volume 0 "
                            "instead so Buddy keeps hearing the call. Mute and volume come back when it ends.")

    def start(self) -> None:
        self.check()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="buddy-mute-keeper", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.check()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.interval + 5)
            self._thread = None
        saved, self.saved = self.saved, None
        if saved is None:
            return
        # Turned the volume up during the meeting: you wanted to hear it, so leave it be.
        if self.read() == SILENT:
            self.write(saved)

    def describe(self) -> dict[str, int]:
        return {"swaps": self.swaps}


def supported() -> bool:
    return sys.platform == "darwin"
