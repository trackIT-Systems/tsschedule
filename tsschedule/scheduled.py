#!/usr/bin/env python3
"""tsOS Schedule Daemon - Automated schedule management service.

This daemon runs as a system service to automatically manage schedule-based
startup and shutdown. It:
- Validates RTC time against known system time sources
- Feeds a valid RTC to chrony as a reference clock
- Loads schedule configuration from YAML file
- Continuously updates startup/shutdown alarms based on schedule
- Handles manual power-on events with configurable delay
- Responds to SIGTERM/SIGINT for graceful shutdown

The daemon should be run as a systemd service for automatic startup.
"""

import argparse
import datetime
import io
import logging
import os
import pathlib
import re
import signal
import threading
import time

import smbus2
import yaml

from . import ActionReason, ButtonEntry, ScheduleConfiguration, detect_hardware
from .backends.base import PowerManager
from .backends.raspberrypi5 import RaspberryPi5
from .backends.wittypi4 import WittyPi4, WittyPiException
from .chronysock import RtcFeeder
from .__main__ import parser
from .journal import log_handler

parser.prog = "tsscheduled"
parser.usage = "daemon to configure and handle schedule-based power management"
parser.add_argument(
    "-s", "--schedule", type=argparse.FileType("r"), help="YML schedule configuration", default="schedule.yml"
)

logger = logging.getLogger(__name__)

# action reasons of a manual start, which keep the system on for the button delay
MANUAL_START_REASONS = [
    ActionReason.REASON_NA,
    ActionReason.BUTTON_CLICK,
    ActionReason.VOLTAGE_RESTORE,
    ActionReason.POWER_CONNECTED,
]

# seconds between two checks of the schedule
CHECK_INTERVAL = 60.0

# clock sources to check the RTC against
FAKE_HWCLOCK_PATH = pathlib.Path("/etc/fake-hwclock.data")
TIMESYNC_CLOCK_PATH = pathlib.Path("/var/lib/systemd/timesync/clock")
CHRONY_DRIFT_PATH = pathlib.Path("/var/lib/chrony/chrony.drift")


class ScheduleLoader(yaml.SafeLoader):
    """YAML loader that reads times like 18:00 as strings.

    YAML 1.1 reads an unquoted 18:00 as the base-60 integer 1080, but 08:00 as a string.
    """


ScheduleLoader.yaml_implicit_resolvers = {
    first: list(resolvers) for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
for _first in "0123456789":
    ScheduleLoader.yaml_implicit_resolvers.setdefault(_first, []).insert(
        0, ("tag:yaml.org,2002:str", re.compile(r"^[0-9]+(?::[0-5]?[0-9])+$"))
    )


def load_schedule(stream) -> dict:
    """Read a YAML schedule configuration, keeping unquoted times as strings."""
    return yaml.load(stream, Loader=ScheduleLoader)


def fake_hwclock() -> datetime.datetime:
    """Read time from fake-hwclock timestamp file.

    The fake-hwclock package saves system time to a file on shutdown,
    allowing restoration on systems without battery-backed RTC.

    Returns:
        Datetime read from /etc/fake-hwclock.data

    Raises:
        FileNotFoundError: If fake-hwclock.data doesn't exist
    """
    with FAKE_HWCLOCK_PATH.open(encoding="ascii") as fp:
        data = fp.read()

    ts = datetime.datetime.strptime(data, "%Y-%m-%d %H:%M:%S\n").replace(tzinfo=datetime.timezone.utc).astimezone()
    logger.info("Read fake_hwclock: %s", ts)
    return ts


def systemd_timesync_clock() -> datetime.datetime:
    """Read last time synchronization from systemd-timesyncd.

    Uses modification time of systemd's timesync clock file to determine
    when NTP last synchronized the system clock.

    Returns:
        Datetime of last systemd timesync update

    Raises:
        FileNotFoundError: If timesync clock file doesn't exist
    """
    # get last modification date of /var/lib/systemd/timesync/clock
    ts = datetime.datetime.fromtimestamp(TIMESYNC_CLOCK_PATH.stat().st_mtime).astimezone()
    logger.info("Read systemd_timesync_clock: %s", ts)
    return ts


def chrony_drift_clock() -> datetime.datetime:
    """Read last time synchronization from chrony.

    Uses modification time of chrony's drift file to determine when chrony
    last updated the system clock.

    Returns:
        Datetime of last chrony drift file update

    Raises:
        FileNotFoundError: If chrony drift file doesn't exist
    """
    # get last modification date of /var/lib/chrony/chrony.drift
    ts = datetime.datetime.fromtimestamp(CHRONY_DRIFT_PATH.stat().st_mtime).astimezone()
    logger.info("Read chrony_drift_clock: %s", ts)
    return ts


def last_known_time() -> datetime.datetime:
    """Determine the most recent plausible system time from available sources.

    Checks multiple time sources in order to validate RTC time:
    1. fake-hwclock (if available)
    2. systemd-timesyncd (if available)
    3. chrony (if available)

    Returns:
        Most recent timestamp from available clock sources

    Raises:
        RuntimeError: If no clock source files are available
    """
    # read all three clocks and return the most recent one
    # note: files might not exist, which will throw an exception that needs to be caught
    clocks = []

    # Try to read fake_hwclock
    try:
        clocks.append(fake_hwclock())
    except (OSError, ValueError) as e:
        logger.debug("Could not read fake_hwclock: %s", e)

    # Try to read systemd_timesync_clock
    try:
        clocks.append(systemd_timesync_clock())
    except OSError as e:
        logger.debug("Could not read systemd_timesync_clock: %s", e)

    # Try to read chrony_drift_clock
    try:
        clocks.append(chrony_drift_clock())
    except OSError as e:
        logger.debug("Could not read chrony_drift_clock: %s", e)

    if not clocks:
        raise RuntimeError("No clock sources available - all clock files are missing")

    return max(clocks)


def _combine_startup(
    next_startup: datetime.datetime | None, next_recovery: datetime.datetime | None
) -> tuple[datetime.datetime | None, datetime.datetime | None]:
    """Combine scheduled startup with brownout-recovery grid wake.

    Returns:
        The effective startup, and the recovery wake if it was selected over the scheduled startup.
    """
    candidates = [t for t in (next_startup, next_recovery) if t is not None]
    effective_startup = min(candidates) if candidates else None
    if next_recovery and effective_startup == next_recovery and next_recovery != next_startup:
        return effective_startup, next_recovery
    return effective_startup, None


def _effective_startup(sc: ScheduleConfiguration, now: datetime.datetime | None = None) -> datetime.datetime | None:
    """Combine scheduled startup with brownout-recovery grid wake."""
    return _combine_startup(sc.next_startup(now), sc.next_recovery(now))[0]


class PowerManagerDaemon(threading.Thread):
    """Daemon thread for managing power management schedules automatically.

    This class works with PowerManager instances (WittyPi4 or RaspberryPi5) to:
    - Run as a background thread
    - Validate RTC time on startup
    - Load and apply schedule configuration
    - Continuously update alarms based on schedule
    - Handle manual power-on with button delay
    - Respond to SIGTERM/SIGINT for graceful shutdown

    Args:
        device: PowerManager instance (WittyPi4 or RaspberryPi5)
        schedule: Open file handle to YAML schedule configuration
    """

    def __init__(self, device: PowerManager, schedule: io.TextIOWrapper):
        super().__init__()
        self._device = device
        self._stop = threading.Event()
        self._schedule = schedule
        # the device is used by the loop and the RTC feeder
        self._lock = threading.Lock()
        self._feeder: RtcFeeder | None = None
        # last alarms and selected recovery wake, to log them only when they change
        self._alarms: tuple | None = None
        self._recovery_wake: datetime.datetime | None = None

    def terminate(self, sig):
        """Handle termination signals gracefully.

        Args:
            sig: Signal number received (SIGTERM or SIGINT)
        """
        logger.info("Caught %s, terminating", signal.Signals(sig).name)
        self._stop.set()

    def run(self):
        """Main daemon loop.

        Performs startup validation, loads schedule configuration, and continuously
        updates startup/shutdown alarms. Runs until terminated by signal.

        Exit codes:
            3: RTC time validation failed (lost its time, implausible, or not matching the system clock)
        """
        signal.signal(signal.SIGINT, lambda sig, _: self.terminate(sig))
        signal.signal(signal.SIGTERM, lambda sig, _: self.terminate(sig))

        logger.info("Welcome to %s, action reason: %s", parser.prog, self._device.action_reason)
        self._device.clear_flags()

        if isinstance(self._device, RaspberryPi5):
            status = self._device.get_status()
            logger.info("Power supply: max_current=%s mA", status.get("Max Current (mA)"))
            if self._device.pm_rsts is not None:
                logger.info(
                    "Boot reset (PM_RSTS): %s (0x%x)",
                    status["PM RSTs Reasons"],
                    self._device.pm_rsts,
                )
            if self._device.power_reset:
                logger.warning(
                    "PMIC reset detected: %s (0x%x)",
                    status["Power Reset Reasons"],
                    self._device.power_reset,
                )
            if self._device.usb_over_current_detected:
                logger.warning("USB overcurrent detected during boot")

        # Hardware-specific configuration (only for WittyPi4)
        if isinstance(self._device, WittyPi4):
            # setting default on
            self._device.default_on = True
            self._device.default_on_delay = 1

            # setting power cut delay
            self._device.power_cut_delay = 25

        try:
            if not self._device.rtc_valid():
                logger.error("RTC lost its time (oscillator stopped), connect to GPS/internet and wait for timesync")
                exit(3)

            # check clock plausibility
            if self._device.rtc_datetime < last_known_time():
                logger.error(
                    "RTC is implausible (%s), connect to GPS/internet and wait for timesync", self._device.rtc_datetime
                )
                exit(3)

            # check RTC and systemclock matching
            if not self._device.rtc_sysclock_match(threshold=datetime.timedelta(seconds=5)):
                logger.error("RTC does not match system clock, check system configuration")
                exit(3)

        except ValueError:
            logger.error("RTC is unset, connect to GPS/internet and wait for timesync")
            exit(3)
        except RuntimeError as e:
            logger.error("Can't check RTC plausibility: %s", e)
            exit(3)

        # the RTC is trusted: chrony gets it as a reference clock (refid RTC), and its sync
        # releases time-sync.target
        logger.info("RTC is valid")
        self._feeder = RtcFeeder(self._device, self._lock)
        self._feeder.start()

        # read schedule configuration
        schedule_raw = load_schedule(self._schedule)
        sc = ScheduleConfiguration(schedule_raw)

        with self._lock:
            self._add_button_entry(sc, self._device.rtc_datetime)

        while not self._stop.is_set():
            with self._lock:
                if self._update_alarms(sc, self._device.rtc_datetime):
                    break

            # wait for the next check, the shutdown time or a signal
            self._stop.wait(self._next_wait(self._device.rtc_datetime))

        self._feeder.stop()
        with self._lock:
            self._set_termination_alarms(sc)
        logger.info("Bye from tsscheduled")

    def _next_wait(self, now: datetime.datetime) -> float:
        """Seconds until the next loop: the regular check, or earlier if the shutdown is due.

        Without this, a shutdown just after a check waited for the next one, up to 60 s late
        (tsschedule#2). The RTC reads whole seconds, so waking up a little early only adds a
        short extra check.

        Args:
            now: Current time, as read from the RTC
        """
        shutdown_dt = self._device.get_shutdown_datetime()
        if shutdown_dt is None:
            return CHECK_INTERVAL
        return min(CHECK_INTERVAL, max(1.0, (shutdown_dt - now).total_seconds()))

    def _add_button_entry(self, sc: ScheduleConfiguration, now: datetime.datetime):
        """Keep the system on for the button delay after a manual start or a start outside of the schedule.

        Args:
            sc: Schedule configuration to add the ButtonEntry to
            now: Current time, as read from the RTC
        """
        reason = self._device.action_reason
        if reason in MANUAL_START_REASONS:
            logger.info("Started by %s", reason)
        elif not sc.active(now):
            logger.info("Started by %s outside of the schedule, handling it like a button press", reason)
        else:
            return

        button_entry = ButtonEntry(sc.button_delay)
        logger.info("Adding %s", button_entry)
        sc.entries.append(button_entry)

    def _update_alarms(self, sc: ScheduleConfiguration, now: datetime.datetime) -> bool:
        """Set both alarms from the schedule, and shut down if we shouldn't be running.

        Args:
            sc: Schedule configuration to follow
            now: Current time, as read from the RTC

        Returns:
            True if a shutdown was triggered.
        """
        next_startup = sc.next_startup(now)
        next_recovery = sc.next_recovery(now)
        effective_startup, recovery_wake = _combine_startup(next_startup, next_recovery)
        next_shutdown = sc.next_shutdown(now)

        # this runs every minute: log at INFO only what changed
        if recovery_wake != self._recovery_wake:
            if recovery_wake:
                logger.info("Recovery grid wake selected: %s", recovery_wake)
            self._recovery_wake = recovery_wake
        elif recovery_wake:
            logger.debug("Recovery grid wake selected: %s", recovery_wake)

        alarms = (next_shutdown, next_startup, next_recovery, effective_startup)
        log = logger.info if alarms != self._alarms else logger.debug
        log(
            "Setting next_shutdown: %s, next_startup: %s, next_recovery: %s, effective_startup: %s",
            *alarms,
        )
        self._alarms = alarms
        self._device.set_startup_datetime(effective_startup)
        self._device.set_shutdown_datetime(next_shutdown)

        # Check if shutdown time has arrived
        shutdown_dt = self._device.get_shutdown_datetime()
        if shutdown_dt and shutdown_dt <= now:
            logger.info("Shutdown time has arrived, shutting down")
            os.system("shutdown 0")
            return True

        # Check for hardware shutdown triggers (WittyPi 4 only: the Pi 5's boot diagnostics
        # describe the previous run)
        reason = self._device.shutdown_reason
        if reason:
            logger.warning("Alarm %s fired, shutting down", reason)
            os.system("shutdown 0")
            return True

        return False

    def _set_termination_alarms(self, sc: ScheduleConfiguration):
        """Clear the shutdown alarm and set the next startup before powering off."""
        self._device.set_shutdown_datetime(None)
        self._device.set_startup_datetime(_effective_startup(sc, self._device.rtc_datetime))
        logger.info(
            "Terminating, set ScheduleConfiguration shutdown: %s, startup: %s",
            self._device.get_shutdown_datetime(),
            self._device.get_startup_datetime(),
        )


def main():
    """Entry point for tsscheduled daemon.

    Parses command-line arguments, initializes logging, detects hardware,
    connects to power management hardware, and starts the daemon loop.

    Exit codes:
        1: Failed to connect to power management hardware
        2: No supported hardware detected
        3: RTC validation failed (set by daemon.run())
    """
    args = parser.parse_args()

    # configure logging
    logging_level = max(0, logging.WARN - (args.verbose * 10))
    logging_handler = log_handler("tsscheduled")
    logging_handler.setLevel(logging_level)
    logging.basicConfig(level=logging.DEBUG, handlers=[logging_handler])

    # Detect hardware
    hardware_type = detect_hardware()
    if not hardware_type:
        logger.error("No supported power management hardware detected, terminating")
        exit(2)

    logger.info("Detected hardware: %s", hardware_type)

    # Initialize appropriate device
    try:
        if hardware_type == "wittypi4":
            bus = smbus2.SMBus(bus=args.bus, force=args.force)
            device = WittyPi4(bus, args.addr)
        elif hardware_type == "raspberrypi5":
            device = RaspberryPi5()
        else:
            logger.error("Unknown hardware type: %s", hardware_type)
            exit(2)
    except WittyPiException as ex:
        logger.error("Cannot connect to power management hardware, terminating: %s", ex)
        exit(1)

    # Create and run daemon
    daemon = PowerManagerDaemon(device, args.schedule)
    daemon.run()


if __name__ == "__main__":
    main()

