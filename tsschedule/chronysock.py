"""Feed the RTC to chrony as a reference clock, once the RTC has passed the daemon's check.

chrony's SOCK reference clock (in tsOS: `refclock SOCK /run/chrony/rtc.sock refid RTC`) reads
samples from a Unix datagram socket: the system time of a measurement and the offset of the
reference clock from it. chrony then treats the RTC as a time source of its own, which NTP and
GNSS outrank, and clears the kernel's STA_UNSYNC once it has selected it. `time-sync.target`
follows through `chrony-wait.service`.
"""

import logging
import math
import pathlib
import socket
import struct
import threading
import time

from .backends.base import PowerManager

logger = logging.getLogger(__name__)

SOCKET_PATH = pathlib.Path("/run/chrony/rtc.sock")
# One sample per RTC second: chrony (poll 2, filter 3) takes the median of the samples of every
# 4 s, and selects the RTC after three such polls, about 12 s after the first sample.
INTERVAL_S = 1
# The next edge is predicted from the last one; the seconds are only polled from this long before
# it, every POLL_S, so a sample costs a few register reads instead of a second of polling.
LEAD_S = 0.05
POLL_S = 0.005

# chrony's struct sock_sample: struct timeval tv; double offset; int pulse; int leap; int _pad; int magic
SOCK_SAMPLE = struct.Struct("@lldiiii")
SOCK_MAGIC = 0x534F434B


def pack_sample(system_time: float, offset: float) -> bytes:
    """A sample for chrony: at `system_time` (Unix seconds), the RTC was `offset` seconds ahead."""
    sec = math.floor(system_time)
    usec = min(int((system_time - sec) * 1e6), 999999)
    return SOCK_SAMPLE.pack(sec, usec, offset, 0, 0, 0, SOCK_MAGIC)


class RtcFeeder(threading.Thread):
    """Sends a sample of the RTC to chrony every `interval` seconds until stopped.

    Args:
        device: The power manager whose RTC is fed
        lock: Held while reading the RTC, so the daemon's own use of the device does not interleave
        path: chrony's socket
        interval: Whole seconds between two samples
    """

    def __init__(
        self,
        device: PowerManager,
        lock: threading.Lock,
        path: pathlib.Path = SOCKET_PATH,
        interval: float = INTERVAL_S,
    ):
        super().__init__(name="rtc-feeder", daemon=True)
        self._device = device
        self._lock = lock
        self._path = path
        self._interval = interval
        # Not `_stop`: that would hide threading.Thread._stop(), which join() calls on Python < 3.13
        self._stopping = threading.Event()
        # the last error, to log a failure once until it changes or the feeding works again
        self._error: str | None = None
        self._fed = False
        # When the next RTC second is expected to begin, on the monotonic clock (which chrony's
        # corrections of the system clock do not move); None until the first edge is found
        self._next: float | None = None

    def stop(self):
        self._stopping.set()

    def feed(self) -> float:
        """Measure the RTC at its next second and send the sample; returns the offset."""
        with self._lock:
            rtc, at = self._device.rtc_edge(interval=POLL_S)
        self._next = time.monotonic() - (time.time() - at) + self._interval
        offset = rtc.timestamp() - at
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(pack_sample(at, offset), str(self._path))
        return offset

    def run(self):
        while not self._stopping.is_set():
            # wait until just before the predicted edge; a missed edge costs one more second
            if self._next is not None and self._stopping.wait(max(0.0, self._next - LEAD_S - time.monotonic())):
                break
            try:
                offset = self.feed()
            except (OSError, ValueError) as e:
                self._next = None
                self._failed(e)
                self._stopping.wait(self._interval)
            else:
                self._succeeded(offset)

    def _failed(self, e: Exception):
        error = str(e)
        if error != self._error:
            logger.warning("Can't feed the RTC to chrony: %s", error)
            self._error = error

    def _succeeded(self, offset: float):
        if self._error is not None:
            logger.info("Feeding the RTC to chrony again, offset %.3f s", offset)
            self._error = None
        elif not self._fed:
            logger.info("Feeding the RTC to chrony, offset %.3f s", offset)
        self._fed = True
