"""Base class for power management hardware backends.

This module provides the abstract base class for power management hardware
with RTC and alarm capabilities.
"""

import datetime
import logging
import time

from .. import ActionReason

logger = logging.getLogger(__name__)


class PowerManager:
    """Base class for power management hardware with RTC and alarm capabilities.

    This abstract base class defines the common interface for power management
    devices that support RTC operations and wake/sleep scheduling. Subclasses
    implement platform-specific functionality.

    Common interface:
    - RTC datetime read/write
    - Startup/shutdown alarm configuration
    - Action reason detection
    - RTC/system clock synchronization checking
    """

    def __init__(self, tz=datetime.UTC):
        """Initialize power manager.

        Args:
            tz: Timezone for RTC operations (default: UTC)
        """
        self._tz = tz
        # alarms whose time is in the past, so the warning is logged once per occurrence
        self._alarms_in_past: set[str] = set()

    def _check_in_past(self, alarm: str, ts: datetime.datetime | None, now: datetime.datetime | None = None):
        """Warn when an alarm time is in the past, once until it is not anymore.

        The daemon sets the alarms every minute; repeats are logged at DEBUG.

        Args:
            alarm: Name of the alarm, as it starts the message (e.g. "Startup")
            ts: Alarm time, or None if the alarm is cleared
            now: Current time to compare against; not needed when ts is None
        """
        if ts is not None and now is not None and ts < now:
            if alarm in self._alarms_in_past:
                logger.debug("%s time is still in the past: %s", alarm, ts)
            else:
                logger.warning("%s time is in the past: %s", alarm, ts)
                self._alarms_in_past.add(alarm)
        elif alarm in self._alarms_in_past:
            if ts is None:
                logger.info("%s alarm cleared, its time is no longer in the past", alarm)
            else:
                logger.info("%s time is no longer in the past: %s", alarm, ts)
            self._alarms_in_past.discard(alarm)

    @property
    def rtc_datetime(self) -> datetime.datetime:
        """Get the current RTC datetime.

        Returns:
            Current datetime from RTC, converted to configured timezone.
        """
        raise NotImplementedError

    @rtc_datetime.setter
    def rtc_datetime(self, value: datetime.datetime):
        """Set the RTC datetime.

        Args:
            value: Datetime to set (will be converted to configured timezone).
        """
        raise NotImplementedError

    def rtc_valid(self) -> bool:
        """Whether the RTC still keeps time.

        False when the RTC reports that it lost its time, e.g. its oscillator stopped after
        a power loss without battery.
        """
        raise NotImplementedError

    def rtc_second(self) -> int:
        """The seconds of the RTC; cheaper than `rtc_datetime` where the hardware allows it."""
        return self.rtc_datetime.second

    def rtc_edge(self, timeout: float = 1.5, interval: float = 0.01) -> tuple[datetime.datetime, float]:
        """Wait for the RTC's next second and return its time and the system time of that moment.

        The RTC counts whole seconds, so a single read is up to 1 s behind. Polling the seconds
        until they change finds the start of a second to about the polling interval.

        Args:
            timeout: Longest wait for the seconds to change
            interval: Pause between two reads of the seconds

        Returns:
            The RTC time at the start of the new second, and the system time (Unix seconds) then.

        Raises:
            TimeoutError: The seconds did not change within `timeout`, or changed again while
                the full time was read.
        """

        def read() -> tuple[int, float]:
            before = time.time()
            second = self.rtc_second()
            return second, (before + time.time()) / 2

        first, prev_at = read()
        deadline = prev_at + timeout
        while True:
            time.sleep(interval)
            second, at = read()
            if second != first:
                break
            if at > deadline:
                raise TimeoutError("The RTC's seconds did not change")
            prev_at = at
        rtc = self.rtc_datetime
        if rtc.second != second:
            raise TimeoutError("The RTC's seconds changed while reading its time")
        return rtc, (prev_at + at) / 2

    def set_startup_datetime(self, ts: datetime.datetime | None):
        """Set the scheduled startup time.

        Args:
            ts: Datetime to power on, or None to disable alarm.
        """
        raise NotImplementedError

    def get_startup_datetime(self) -> datetime.datetime | None:
        """Get the currently configured startup time.

        Returns:
            Datetime when next startup is scheduled, or None if alarm disabled.
        """
        raise NotImplementedError

    def set_shutdown_datetime(self, ts: datetime.datetime | None):
        """Set the scheduled shutdown time.

        Args:
            ts: Datetime to shut down, or None to disable alarm.
        """
        raise NotImplementedError

    def get_shutdown_datetime(self) -> datetime.datetime | None:
        """Get the currently configured shutdown time.

        Returns:
            Datetime when next shutdown is scheduled, or None if alarm disabled.
        """
        raise NotImplementedError

    def clear_flags(self):
        """Clear all alarm flags.

        Should be called after boot to acknowledge alarm triggers.
        """
        raise NotImplementedError

    @property
    def action_reason(self) -> ActionReason:
        """Get the reason for the current power state.

        Returns:
            ActionReason enum indicating why the system was powered on.
        """
        raise NotImplementedError

    @property
    def shutdown_reason(self) -> ActionReason | None:
        """Get the reason why the hardware wants the system to shut down now, if any.

        Only backends whose action reason describes the current state return one. The
        Raspberry Pi 5's boot diagnostics say why the previous run ended, so it has none.

        Returns:
            ActionReason the daemon should shut down for, or None.
        """
        return None

    def rtc_sysclock_match(self, threshold=datetime.timedelta(seconds=2)) -> bool:
        """Check if RTC time matches system clock within threshold.

        Args:
            threshold: Maximum allowed time difference (default: 2 seconds)

        Returns:
            True if RTC and system clock are within threshold, False otherwise.
        """
        return abs(self.rtc_datetime - datetime.datetime.now(tz=self._tz)) < threshold

