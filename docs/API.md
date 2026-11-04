# tsOS Schedule Daemon Python API Reference

This document provides comprehensive API reference for developers using the tsOS Schedule Daemon (tsschedule) Python library.

## Table of Contents

- [Quick Start](#quick-start)
- [Installation](#installation)
- [Hardware Detection](#hardware-detection)
- [Core Classes](#core-classes)
  - [PowerManager](#powermanager)
  - [WittyPi4](#wittypi4)
  - [RaspberryPi5](#raspberrypi5)
  - [ScheduleConfiguration](#scheduleconfiguration)
  - [ActionReason](#actionreason)
- [Hardware Monitoring](#hardware-monitoring)
- [Schedule Management](#schedule-management)
- [Alarm Configuration](#alarm-configuration)
- [RTC Operations](#rtc-operations)
- [Configuration Properties](#configuration-properties)
- [Constants Reference](#constants-reference)
- [Exception Handling](#exception-handling)

## Quick Start

### Using Hardware Detection (Recommended)

```python
from tsschedule import detect_hardware
from tsschedule.backends.raspberrypi5 import RaspberryPi5
from tsschedule.backends.wittypi4 import WittyPi4
import smbus2
import datetime

# Automatically detect hardware
hardware_type = detect_hardware()
if hardware_type == "wittypi4":
    bus = smbus2.SMBus(1, force=True)
    device = WittyPi4(bus)
elif hardware_type == "raspberrypi5":
    device = RaspberryPi5()
else:
    raise RuntimeError("No supported hardware detected")

# Read hardware status
print(f"RTC Time: {device.rtc_datetime}")
print(f"Startup Reason: {device.action_reason}")

# WittyPi4-specific features
if isinstance(device, WittyPi4):
    print(f"Input Voltage: {device.voltage_in}V")
    print(f"Output Voltage: {device.voltage_out}V")
    print(f"Current: {device.current_out}A")
    print(f"Temperature: {device.lm75b_temperature}°C")

# Schedule next startup in 1 hour
device.set_startup_datetime(datetime.datetime.now() + datetime.timedelta(hours=1))

# Schedule shutdown in 30 minutes
device.set_shutdown_datetime(datetime.datetime.now() + datetime.timedelta(minutes=30))
```

### Direct Backend Usage

```python
import smbus2
from tsschedule.backends.wittypi4 import WittyPi4
import datetime

# Initialize WittyPi 4 backend directly
bus = smbus2.SMBus(1, force=True)
wp = WittyPi4(bus)

# Read hardware status
print(f"Input Voltage: {wp.voltage_in}V")
print(f"Output Voltage: {wp.voltage_out}V")
print(f"Current: {wp.current_out}A")
print(f"Temperature: {wp.lm75b_temperature}°C")
print(f"RTC Time: {wp.rtc_datetime}")
print(f"Startup Reason: {wp.action_reason}")

# Schedule next startup in 1 hour
wp.set_startup_datetime(datetime.datetime.now() + datetime.timedelta(hours=1))

# Schedule shutdown in 30 minutes
wp.set_shutdown_datetime(datetime.datetime.now() + datetime.timedelta(minutes=30))
```

## Installation

```bash
# Using pip
pip install -e .

# Using pdm
pdm install
```

## Hardware Detection

The `detect_hardware()` function automatically detects which power management hardware is available on the system.

### detect_hardware()

```python
from tsschedule import detect_hardware

# Detect hardware automatically
hardware_type = detect_hardware()
# Returns: "wittypi4", "raspberrypi5", or None

if hardware_type == "wittypi4":
    # Initialize WittyPi 4 backend
    ...
elif hardware_type == "raspberrypi5":
    # Initialize Raspberry Pi 5 backend
    ...
```

**Parameters:**
- `manual_override` (str, optional): If provided, return this value without detection. Valid values: "wittypi4", "raspberrypi5"

**Returns:**
- `str | None`: "wittypi4" if WittyPi hardware detected, "raspberrypi5" if Raspberry Pi 5 detected, or None if neither detected

**Example:**

```python
from tsschedule import detect_hardware
from tsschedule.backends.raspberrypi5 import RaspberryPi5
from tsschedule.backends.wittypi4 import WittyPi4
import smbus2

hardware_type = detect_hardware()
if hardware_type == "wittypi4":
    bus = smbus2.SMBus(1, force=True)
    device = WittyPi4(bus)
elif hardware_type == "raspberrypi5":
    device = RaspberryPi5()
else:
    raise RuntimeError("No supported hardware detected")
```

## Core Classes

### PowerManager

Abstract base class for power management hardware backends. Both `WittyPi4` and `RaspberryPi5` inherit from this class.

**Common Interface:**
- `rtc_datetime`: Get/set RTC datetime
- `set_startup_datetime(ts)`: Set scheduled startup time
- `get_startup_datetime()`: Get currently configured startup time
- `set_shutdown_datetime(ts)`: Set scheduled shutdown time
- `get_shutdown_datetime()`: Get currently configured shutdown time
- `clear_flags()`: Clear all alarm flags
- `action_reason`: Get reason for current power state
- `rtc_sysclock_match(threshold)`: Check if RTC matches system clock
- `rtc_valid()`: Whether the RTC still keeps time (WittyPi 4: the PCF85063's oscillator-stop flag; Raspberry Pi 5: the kernel can read it)
- `rtc_edge()`: Wait for the RTC's next second; returns its time and the system time of that moment

**Example:**

```python
from tsschedule.backends.base import PowerManager
from tsschedule.backends.wittypi4 import WittyPi4
from tsschedule.backends.raspberrypi5 import RaspberryPi5

# Both backends implement PowerManager interface
device: PowerManager = WittyPi4()  # or RaspberryPi5()

# Common operations work on both
device.set_startup_datetime(...)
device.set_shutdown_datetime(...)
```

### WittyPi4

Main interface to WittyPi 4 power management hardware.

**Constructor:**

```python
WittyPi4(bus=None, addr=0x08, tz=datetime.UTC)
```

**Parameters:**
- `bus` (SMBus, optional): SMBus instance for I2C communication. If None, creates `SMBus(1, force=True)`
- `addr` (int, optional): I2C address of WittyPi microcontroller (default: 0x08)
- `tz` (tzinfo, optional): Timezone for RTC operations (default: UTC)

**Raises:**
- `WittyPiException`: If device not found or firmware ID doesn't match (expected 0x26)

**Example:**

```python
import smbus2
from tsschedule.backends.wittypi4 import WittyPi4

bus = smbus2.SMBus(1, force=True)
wp = WittyPi4(bus)
```

### RaspberryPi5

Interface to Raspberry Pi 5 onboard RTC for sleep/wake operations.

**Constructor:**

```python
RaspberryPi5(tz=datetime.UTC, check_eeprom=True)
```

**Parameters:**
- `tz` (tzinfo, optional): Timezone for RTC operations (default: UTC)
- `check_eeprom` (bool, optional): If True (default), check and configure EEPROM settings

**Raises:**
- `WittyPiException`: If RTC wakealarm interface is not available

**Features:**
- RTC datetime operations
- Wake alarm configuration via sysfs
- System shutdown with wake scheduling
- Automatic EEPROM configuration checking
- Boot-time reset and power diagnostics via device-tree (`pm_rsts`, `power_reset`, `max_current`, `usb_over_current_detected`)

**Limitations:**
- No live voltage/current monitoring (WittyPi4 only)
- No temperature monitoring (WittyPi4 only)
- No hardware power cut delays (WittyPi4 only)
- Partial wake/power-reset reason detection via device-tree at boot

**Power Diagnostics Properties:**
- `pm_rsts`: Raw PM_RSTS reset-reason register (`int | None`, same as `vcgencmd get_rsts`)
- `pm_rsts_reasons`: Decoded boot reset reason names (`list[str]`)
- `power_reset`: Raw PMIC reset bitfield (`int | None`)
- `power_reset_reasons`: Decoded reason names (`list[str]`)
- `max_current`: Negotiated PSU limit in mA (`int | None`)
- `usb_over_current_detected`: USB overcurrent during boot (`bool | None`)
- `get_status()`: Dictionary with all power diagnostic values

**Example:**

```python
from tsschedule.backends.raspberrypi5 import RaspberryPi5
import datetime

# Initialize Raspberry Pi 5 backend
pi5 = RaspberryPi5()

# Read RTC time
print(f"RTC Time: {pi5.rtc_datetime}")

# Schedule wake in 1 hour
pi5.set_startup_datetime(datetime.datetime.now() + datetime.timedelta(hours=1))

# Schedule shutdown in 30 minutes
pi5.set_shutdown_datetime(datetime.datetime.now() + datetime.timedelta(minutes=30))

# Read boot-time power diagnostics
print(pi5.get_status())
print(f"Action reason: {pi5.action_reason}")
```

**Note:** Raspberry Pi 5 requires EEPROM configuration (`POWER_OFF_ON_HALT=1` and `WAKE_ON_GPIO=0`) for proper sleep/wake functionality. The `RaspberryPi5` class automatically checks and configures these settings if `check_eeprom=True` (default).

### ScheduleConfiguration

Manages startup/shutdown scheduling based on time and astronomical events.

**Constructor:**

```python
ScheduleConfiguration(config)
```

**Parameters:**
- `config` (dict): Dictionary containing schedule configuration:
  - `lat` (float, optional): Latitude for astronomical calculations
  - `lon` (float, optional): Longitude for astronomical calculations
  - `tz` (str, optional): Timezone name (e.g., "Europe/Berlin", "America/New_York") for schedule calculations (defaults to system timezone)
  - `force_on` (bool, optional): If True, system stays on indefinitely (default: False)
  - `button_delay` (str, optional): Duration string (e.g., "00:30") to stay on after button press (default: "00:10")
  - `recovery_interval` (str, optional): Brownout-recovery grid period (e.g., `"00:30"`). `"00:00"` or absent disables recovery.
  - `recovery_guard` (str, optional): Guard interval (e.g., `"00:05"`). If the next grid point is closer than this, skip to the following one (default: `"00:00"`)
  - `schedule` (list): List of schedule entry dicts with 'name', 'start', 'stop'

**Example:**

```python
from tsschedule import ScheduleConfiguration

config = {
    'lat': 50.85318,
    'lon': 8.78735,
    'tz': 'Europe/Berlin',  # optional, defaults to system timezone
    'force_on': False,
    'button_delay': '00:30',
    'schedule': [
        {'name': 'morning', 'start': 'sunrise-01:00', 'stop': '12:00'},
        {'name': 'evening', 'start': '18:00', 'stop': 'sunset+01:00'}
    ]
}

sc = ScheduleConfiguration(config)
print(f"Next startup: {sc.next_startup()}")
print(f"Next shutdown: {sc.next_shutdown()}")
print(f"Currently active: {sc.active()}")
```

**Methods:**

- `next_startup(now=None)`: Calculate the next scheduled startup time
- `next_recovery(now=None)`: Calculate the next brownout-recovery grid wake (only during scheduled on-times)
- `next_shutdown(now=None)`: Calculate the next scheduled shutdown time
- `active(now=None)`: Check if system should be powered on at given time

**Recovery grid examples** (with `recovery_interval: "00:30"`, `recovery_guard: "00:05"`):

| Current time | Next recovery wake |
|---|---|
| 01:47 | 02:00 |
| 02:03 | 02:30 |
| 01:56 | 02:30 (02:00 skipped: only 4 min away, less than guard) |

Recovery wakes are only returned when the schedule is active at that grid time.

### ActionReason

Enumeration of possible reasons for power state changes.

**Values:**
- `ALARM_STARTUP (0x01)`: Scheduled startup via Alarm 1
- `ALARM_SHUTDOWN (0x02)`: Scheduled shutdown via Alarm 2
- `BUTTON_CLICK (0x03)`: Manual power button press
- `LOW_VOLTAGE (0x04)`: Shutdown triggered by low input voltage
- `VOLTAGE_RESTORE (0x05)`: Startup after voltage restored above threshold
- `OVER_TEMPERATURE (0x06)`: Shutdown triggered by high temperature
- `BELOW_TEMPERATURE (0x07)`: Shutdown triggered by low temperature
- `ALARM_STARTUP_DELAYED (0x08)`: Startup alarm with configured delay
- `POWER_CONNECTED (0x0A)`: Power source connected
- `REBOOT (0x0B)`: System reboot
- `GUARANTEED_WAKE (0x0C)`: Startup via guaranteed wake feature

**Example:**

```python
from tsschedule.backends.wittypi4 import WittyPi4
from tsschedule import ActionReason

wp = WittyPi4()
if wp.action_reason == ActionReason.BUTTON_CLICK:
    print("Powered on by button press")
elif wp.action_reason == ActionReason.ALARM_STARTUP:
    print("Powered on by scheduled alarm")
```

## Hardware Monitoring

### Voltage and Current

Read input/output voltage and current consumption:

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Voltage readings (in Volts)
input_voltage = wp.voltage_in
output_voltage = wp.voltage_out

# Current reading (in Amperes)
output_current = wp.current_out

# Power calculation (in Watts)
power = wp.watts_out  # or: voltage_out * current_out
```

### Temperature Monitoring

Read temperature from onboard LM75B sensor:

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()
temperature = wp.lm75b_temperature  # in Celsius
```

### Status Summary

Get a comprehensive status dictionary:

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()
status = wp.get_status()

# Returns:
# {
#     "Id": 0x26,
#     "Input Voltage (V)": 5.12,
#     "Output Voltage (V)": 5.08,
#     "Output Current (A)": 0.65,
#     "Power Mode": False,
#     "Revision": 0x24,
#     "Temperature (°C)": 32.5
# }
```

## Schedule Management

### YAML Configuration

Create a `schedule.yml` file:

```yaml
# Location coordinates for sunrise/sunset calculations
lat: 50.85318
lon: 8.78735

# Set false to enable schedule, true to stay on indefinitely
force_on: false

# Shutdown delay after manual power-on (HH:MM format, 00:00 disables)
button_delay: "00:30"

# List of schedule entries
schedule:
  - name: morning
    start: sunrise-01:00
    stop: "12:00"
  
  - name: afternoon
    start: "14:00"
    stop: "18:00"
  
  - name: evening
    start: "18:00"
    stop: sunset+01:00
```

### Loading Schedule

```python
import yaml
from tsschedule import ScheduleConfiguration

with open('schedule.yml', 'r') as f:
    config = yaml.safe_load(f)

sc = ScheduleConfiguration(config)
```

### Schedule Queries

```python
# Check if system should be on right now
if sc.active():
    print("System should be on")

# Get next scheduled startup
next_start = sc.next_startup()
if next_start:
    print(f"Next startup: {next_start}")

# Get next scheduled shutdown
next_stop = sc.next_shutdown()
if next_stop:
    print(f"Next shutdown: {next_stop}")
```

## Alarm Configuration

### Setting Alarms

```python
import datetime
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Schedule startup in 1 hour
startup_time = datetime.datetime.now() + datetime.timedelta(hours=1)
wp.set_startup_datetime(startup_time)

# Schedule shutdown in 30 minutes
shutdown_time = datetime.datetime.now() + datetime.timedelta(minutes=30)
wp.set_shutdown_datetime(shutdown_time)

# Disable alarms
wp.set_startup_datetime(None)
wp.set_shutdown_datetime(None)
```

### Reading Alarms

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Get currently configured alarms
next_startup = wp.get_startup_datetime()
next_shutdown = wp.get_shutdown_datetime()

print(f"Startup: {next_startup}")
print(f"Shutdown: {next_shutdown}")
```

### Clearing Alarm Flags

After processing an alarm event, clear the flags:

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()
wp.clear_flags()  # Clears alarm1_flag, alarm2_flag, and RTC alarm flag
```

## RTC Operations

### Reading RTC Time

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()
rtc_time = wp.rtc_datetime
print(f"RTC Time: {rtc_time}")
```

### Setting RTC Time

```python
import datetime
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Set RTC to current system time
wp.rtc_datetime = datetime.datetime.now()

# Set RTC to specific time
wp.rtc_datetime = datetime.datetime(2024, 10, 17, 12, 30, 0)
```

### Validating RTC vs System Clock

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Check if RTC and system clock match (within 2 seconds by default)
if wp.rtc_sysclock_match():
    print("RTC is synchronized with system clock")
else:
    print("RTC and system clock differ!")
    
# Use custom threshold (daemon uses 5 seconds for more lenient checking)
if wp.rtc_sysclock_match(threshold=datetime.timedelta(seconds=5)):
    print("RTC matches within 5 seconds")
```

## Configuration Properties

### Power Management

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Default power on behavior
wp.default_on = True  # Power on when power connected
wp.default_on_delay = 1  # Delay in seconds before default power-on

# Power cut delay (seconds to wait before cutting power after shutdown signal)
wp.power_cut_delay = 25.0
print(f"Power cut delay: {wp.power_cut_delay}s")
```

### Voltage Thresholds

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Low voltage shutdown threshold (in Volts, 0.0 to disable)
wp.lv_threshold = 4.5
print(f"Low voltage threshold: {wp.lv_threshold}V")

# Recovery voltage (voltage to restore power after low voltage shutdown)
wp.recovery_voltage = 4.8
print(f"Recovery voltage: {wp.recovery_voltage}V")
```

### Temperature Actions

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Temperature thresholds (in Celsius)
wp.over_temperature_threshold = 60
wp.over_temperature_action = 1  # 0=nothing, 1=shutdown

wp.below_temperature_threshold = -10
wp.below_temperature_action = 1  # 0=nothing, 1=shutdown
```

### LED and Pulse Configuration

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# LED blink configuration
wp.blink_led = 1  # Enable LED blinking

# Pulse interval for heartbeat signal
wp.pulse_interval = 10  # Interval in 0.1 seconds
```

### Voltage/Current Calibration

Fine-tune voltage and current readings:

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Adjustment values (typically -1.00 to +1.00)
wp.adj_vin = 0.05    # Adjust input voltage reading
wp.adj_vout = -0.02  # Adjust output voltage reading
wp.adj_iout = 0.01   # Adjust output current reading
```

### Dumping All Configuration

```python
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

# Get all readable properties as a dictionary
config = wp.dump_config()
for key, value in config.items():
    print(f"{key}: {value}")
```

## Constants Reference

### I2C Address

```python
from tsschedule import I2C_MC_ADDRESS

# Default I2C address (WittyPi 4)
addr = I2C_MC_ADDRESS  # 0x08
```

### GPIO Pins

```python
from tsschedule import HALT_PIN, SYSUP_PIN

# GPIO pins (BCM numbering, WittyPi 4 specific)
halt_pin = HALT_PIN    # 4  - Shutdown signal from WittyPi
sysup_pin = SYSUP_PIN  # 17 - System running signal to WittyPi
```

### I2C Registers

I2C register addresses are available in backend modules:

```python
from tsschedule.backends.wittypi4 import (
    I2C_ID,
    I2C_VOLTAGE_IN_I,
    I2C_VOLTAGE_OUT_I,
    I2C_CURRENT_OUT_I,
    I2C_POWER_MODE,
    I2C_ACTION_REASON,
    I2C_FW_REVISION,
    # ... and many more
)
```

## Exception Handling

### WittyPiException

Raised when there are communication errors or unexpected hardware responses:

```python
from tsschedule.backends.wittypi4 import WittyPi4, WittyPiException
import smbus2

try:
    bus = smbus2.SMBus(1, force=True)
    wp = WittyPi4(bus)
    print("Connected successfully")
except WittyPiException as e:
    print(f"Failed to connect to hardware backend: {e}")
except OSError as e:
    print(f"I2C communication error: {e}")
```

### Common Error Scenarios

**Device not found:**
```python
# Error: "error reading address 0x08, check device connection"
# Solution: Check I2C wiring and enable I2C in raspi-config
```

**Wrong firmware version:**
```python
# Error: "unknown Firmware Id (got 0xXX, expected 0x26)"
# Solution: Update WittyPi firmware or verify correct device
```

**RTC validation failed (daemon mode):**
```python
# Exit code 3: the RTC lost its time (oscillator stopped), is older than the last known
# system time, or does not match the system clock within 5 s
# Solution: wait for NTP or GNSS sync; chrony's rtcsync then writes the RTC
```

## Advanced Usage

### Using with Context Manager

```python
import smbus2
from tsschedule.backends.wittypi4 import WittyPi4

class WittyPiContext(WittyPi4):
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self._bus.close()

with WittyPiContext() as wp:
    print(wp.voltage_in)
    wp.set_startup_datetime(...)
```

### Monitoring Power Consumption

```python
import time
from tsschedule.backends.wittypi4 import WittyPi4

wp = WittyPi4()

print("Monitoring power consumption (Ctrl+C to stop):")
try:
    while True:
        print(f"Vin: {wp.voltage_in:.2f}V, "
              f"Vout: {wp.voltage_out:.2f}V, "
              f"Iout: {wp.current_out:.2f}A, "
              f"Power: {wp.watts_out:.2f}W")
        time.sleep(1)
except KeyboardInterrupt:
    print("\nStopped")
```

### Schedule with Multiple Time Zones

```python
import datetime
from tsschedule.backends.wittypi4 import WittyPi4

# Use specific timezone for RTC operations
berlin_tz = datetime.timezone(datetime.timedelta(hours=1))
wp = WittyPi4(tz=berlin_tz)

# All RTC operations now use Berlin timezone
print(wp.rtc_datetime)
```

## Multi-Backend Support

The library supports multiple hardware backends through a common `PowerManager` interface:

```python
from tsschedule import detect_hardware
from tsschedule.backends.base import PowerManager
from tsschedule.backends.raspberrypi5 import RaspberryPi5
from tsschedule.backends.wittypi4 import WittyPi4
import smbus2

# Detect and initialize appropriate backend
hardware_type = detect_hardware()
if hardware_type == "wittypi4":
    bus = smbus2.SMBus(1, force=True)
    device: PowerManager = WittyPi4(bus)
elif hardware_type == "raspberrypi5":
    device: PowerManager = RaspberryPi5()
else:
    raise RuntimeError("No supported hardware detected")

# Common interface works for both backends
device.set_startup_datetime(...)
device.set_shutdown_datetime(...)
rtc_time = device.rtc_datetime

# Backend-specific features
if isinstance(device, WittyPi4):
    voltage = device.voltage_in  # WittyPi4 only
    temperature = device.lm75b_temperature  # WittyPi4 only
```

## See Also

- [Main README](../Readme.md) - Software overview and installation
- [WittyPi 4 Setup](WittyPi4.md) - Hardware setup and installation for WittyPi 4
- [Raspberry Pi 5 Setup](RaspberryPi5.md) - Hardware setup and installation for Raspberry Pi 5
- [Example Schedule](../schedule.yml) - Example schedule configuration
- [WittyPi 4 User Manual](https://www.uugear.com/doc/WittyPi4_UserManual.pdf) - Official hardware documentation

