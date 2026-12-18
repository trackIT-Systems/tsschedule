# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
While the major version is 0, minor releases may contain breaking changes.

## [Unreleased]

## [0.8.0] - 2026-12-18

### Changed

- Requires Python 3.13, the version tsOS runs (Debian trixie). CI no longer tests 3.11 and 3.12.
- The minimum dependency versions are those tsOS installs from Debian trixie: smbus2 0.4.3, astral 3.2, pytimeparse 1.1.5 and PyYAML 6.0.2. scheduleparse is 2026.10.3, as in tsOS, which raises `ValueError` for start and stop times it cannot parse instead of reading them as midnight. A new CI job runs the tests with exactly these versions.

## [0.7.1] - 2026-12-15

### Fixed

- Stopping the RTC feeder (`join()`) raised `TypeError` on Python 3.11 and 3.12: its stop event was named `_stop` and hid `threading.Thread._stop()`. Python 3.13, which tsOS runs, was not affected. 0.7.0 was tagged but not released, because its tests failed on 3.11 and 3.12.

## [0.7.0] - 2026-12-15

### Changed

- `tsscheduled` hands a valid RTC to chrony instead of touching
  `/run/systemd/timesync/synchronized`: it sends a sample of the RTC every second to chrony's SOCK
  reference clock at `/run/chrony/rtc.sock` (`refclock SOCK /run/chrony/rtc.sock refid RTC` in
  chrony's configuration), taken at the start of an RTC second. The start is predicted from the
  last one, so a sample costs a few register reads. chrony then counts the RTC as a
  time source of its own, below NTP and GNSS, and the kernel's clock state and
  `time-sync.target` follow chrony alone (tsOS-base#43). Without chrony's socket, the failure is
  logged once and the daemon keeps running.
- The RTC check also rejects an RTC that lost its time: the PCF85063's oscillator-stop flag on the
  WittyPi 4, or an RTC the kernel cannot read on the Raspberry Pi 5 (exit code 3, "RTC lost its
  time"). Previously the WittyPi's flag made the seconds unreadable and was reported as "RTC is
  unset".

- Under systemd, `tsscheduled` logs through `python3-systemd`'s `JournalHandler` (Debian package
  `python3-systemd`) instead of an own implementation of the native protocol. The fields are the
  same, plus `LOGGER`, `THREAD_NAME`, `PROCESS_NAME`, `CODE_ARGS` and, with a traceback,
  `EXCEPTION_TEXT`; messages over 32 KiB are no longer cut. Without `python3-systemd` (macOS) it
  logs to stderr (tsOS-base#44).
- Under systemd, `tsscheduled` logs to the journal with each message's syslog priority,
  `SYSLOG_IDENTIFIER` `tsscheduled` and `CODE_FILE`/`CODE_LINE`/`CODE_FUNC`. Previously every
  line was stored as info. On a terminal, lines are written as `<LEVEL> <logger>: <message>`.
- Logging follows the tsOS logging convention: quiet at the default level `WARNING`, and only
  changes of state at `INFO`. The alarms, the selected recovery wake and "no stop events found",
  which the loop computed every minute, are logged at `INFO` only when they change, repeats at
  `DEBUG`. An alarm time in the past is warned about once until it is resolved, instead of every
  minute. The schedule is summarized in one `INFO` line, with each entry at `DEBUG`.
- An implausible RTC or one that does not match the system clock is logged as an error, as the
  service exits. "No supported power management hardware detected" is logged once, by the caller
  that exits. A termination signal and a scheduled shutdown are logged at `INFO`, not `WARNING`.
- Loggers are named after their module (`tsschedule.scheduled`, `tsschedule.backends.wittypi4`,
  ...), and messages are one sentence without a trailing period.

### Fixed

- A Raspberry Pi 5 no longer shuts down right after a boot that follows a brownout or an
  overheating, even inside a scheduled window. Its boot diagnostics (`power_reset` with
  `under_voltage` or `over_temperature`) say why the previous run ended, but the daemon treated
  them like the WittyPi 4's action reason, which says the MCU is about to cut the power. Only
  backends whose reason describes the current state now trigger a shutdown
  (`PowerManager.shutdown_reason`); on the Pi 5 the reason is only logged (#1).
- The shutdown at the end of a window happens on time. The daemon checked the schedule every 60 s,
  so a shutdown just after a check waited for the next one, up to 60 s late, which could make the
  following wake alarm fire before the system was down. It now waits until the shutdown time if
  that comes before the next check (#2).
- The WittyPi 4 warned "startup time is in the past" for a shutdown time in the past; it now says
  "Shutdown time is in the past".

## [0.6.0] - 2026-10-06

### Changed

- **Breaking:** requires `scheduleparse` 2026.10.2.
- Schedules default to the system timezone with its DST rules instead of a fixed UTC offset.
- On termination, the next startup is computed from the RTC instead of the system clock.
- A start outside the schedule keeps the system on for `button_delay`, like a button press,
  instead of shutting down right away.

### Fixed

- Schedule windows between local midnight and UTC midnight (e.g. 00:01–01:00 in Europe/Berlin)
  were evaluated on the wrong day on the Raspberry Pi 5, whose RTC reads UTC, and never woke
  the system (wittypi4#9).
- An unknown action reason from newer WittyPi firmware crashed `tsscheduled` at startup; it now
  maps to `REASON_NA`.
- A sunrise/sunset schedule entry without a location crashed `tsscheduled` at startup; it is now
  skipped with a warning.
- A bare sun event without an offset (e.g. `start: sunrise`) resolved to midnight; it now
  resolves to the event. Previously only `sunrise+00:00` worked.
- `ButtonEntry` computes the boot time once, so `next_shutdown()` converges.
- WittyPi voltage and current adjustments (`adj_vin`, `adj_vout`, `adj_iout`) were truncated,
  writing values 0.01 off.
- Built wheels contained only metadata and no code.
- Unquoted times like `18:00` in the schedule file were read as numbers and crashed `tsscheduled`.
- Without any clock source to check the RTC against, `tsscheduled` crashed; it now exits with
  code 3. A malformed `/etc/fake-hwclock.data` no longer hides the other clock sources.

### Added

- Tests for both backends, schedule edge cases and the daemon, including two-day simulations with
  the WittyPi firmware's alarm handling and the Raspberry Pi 5 wake alarm.
- CI runs the tests on Python 3.11 to 3.14 and checks that the built wheel installs and runs.
- Pushing a version tag (e.g. `v0.6.0`) runs the tests, builds the package and creates a GitHub
  release with the notes from this changelog and the built package attached.

### Removed

- The unused dependencies `i2cdevice` and `gpiozero`.

## [0.5.0] - 2026-09-17

### Removed

- **Breaking:** The `rtc-pcf85063-wittypi4` kernel RTC driver and device-tree overlay. They now
  live in the separate `wittypi4` DKMS module, which WittyPi 4 setups must install.
  tsschedule only talks to the MCU from userspace.

## [0.4.0] - 2026-07-14

### Added

- Brownout recovery: `recovery_interval` and `recovery_guard` schedule options set periodic
  power-on alarms during scheduled on-times, so a Pi that lost power mid-run comes back up
  without waking during off periods.
- Pi 5 boot-time power diagnostics (`power_reset`, `max_current`, `usb_over_current_detected`)
  read from the device tree.
- Pi 5 `PM_RSTS` reset-reason logging; watchdog resets map to an `ActionReason`.

## [0.3.0] - 2026-01-26

### Added

- Support for the Raspberry Pi Compute Module 5.

## [0.2.0] - 2026-01-08

### Added

- Raspberry Pi 5 backend using the built-in RTC, on a common backend base class.
- `tz` schedule option to set the schedule timezone.
- Raspberry Pi 5 documentation.

### Changed

- **Breaking:** `ScheduleConfiguration` no longer takes a `tz` argument; the timezone comes from
  the `tz` configuration key and defaults to the system timezone.
- `button_delay` now defaults to 10 minutes when absent or invalid.

## [0.1.0] - 2026-01-08

First release as `tsschedule`, formerly `wittypi4`.

### Added

- `tsscheduled` daemon (`tsschedule.scheduled:main`), which shuts down and wakes the Pi
  according to a YAML schedule, with astronomical times from `astral` and button-press entries.
- WittyPi 4 backend in `tsschedule.backends.wittypi4`, with the `rtc-pcf85063-wittypi4`
  kernel RTC driver.
- Locations from `/etc/geolocation`, alternative `fake_hwclock` methods and the
  `wittypid-power.service` systemd unit.
- API and WittyPi 4 documentation.

[Unreleased]: https://github.com/trackIT-Systems/tsschedule/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/trackIT-Systems/tsschedule/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/trackIT-Systems/tsschedule/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/trackIT-Systems/tsschedule/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/trackIT-Systems/tsschedule/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/trackIT-Systems/tsschedule/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/trackIT-Systems/tsschedule/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/trackIT-Systems/tsschedule/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/trackIT-Systems/tsschedule/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/trackIT-Systems/tsschedule/releases/tag/v0.1.0
