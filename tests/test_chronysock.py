"""Tests for feeding the RTC to chrony's SOCK reference clock."""

import datetime
import logging
import pathlib
import socket
import tempfile
import threading
import time

import pytest
from conftest import UTC

from tsschedule import chronysock
from tsschedule.backends.base import PowerManager


def test_sample_has_chronys_layout():
    sample = chronysock.pack_sample(1_700_000_000.25, -0.5)
    assert len(sample) == 40  # sizeof(struct sock_sample) on 64-bit Linux
    sec, usec, offset, pulse, leap, _pad, magic = chronysock.SOCK_SAMPLE.unpack(sample)
    assert (sec, usec, offset, pulse, leap, magic) == (1_700_000_000, 250000, -0.5, 0, 0, 0x534F434B)


class TickingRtc(PowerManager):
    """An RTC whose seconds change after a number of reads."""

    def __init__(self, start: datetime.datetime, reads_per_second: int):
        super().__init__()
        self.start = start
        self.reads_per_second = reads_per_second
        self.reads = 0

    def rtc_second(self) -> int:
        self.reads += 1
        return self._now().second

    @property
    def rtc_datetime(self) -> datetime.datetime:
        return self._now()

    def _now(self) -> datetime.datetime:
        return self.start + datetime.timedelta(seconds=self.reads // self.reads_per_second)


def test_rtc_edge_returns_the_new_second():
    rtc = TickingRtc(datetime.datetime(2025, 12, 8, 12, 0, 0, tzinfo=UTC), reads_per_second=3)
    when, at = rtc.rtc_edge(interval=0)
    assert when == datetime.datetime(2025, 12, 8, 12, 0, 1, tzinfo=UTC)
    assert abs(at - datetime.datetime.now(UTC).timestamp()) < 1


def test_rtc_edge_times_out_on_a_stopped_rtc():
    rtc = TickingRtc(datetime.datetime(2025, 12, 8, 12, 0, 0, tzinfo=UTC), reads_per_second=10**9)
    with pytest.raises(TimeoutError):
        rtc.rtc_edge(timeout=0.05, interval=0.01)


@pytest.fixture
def chrony():
    """A datagram socket where chrony's would be; macOS limits socket paths to 104 bytes."""
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        path = pathlib.Path(tmp) / "rtc.sock"
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.bind(str(path))
            sock.settimeout(2)
            yield path, sock


def test_feed_sends_the_rtc_offset(chrony):
    path, sock = chrony
    rtc = TickingRtc(datetime.datetime.now(UTC).replace(microsecond=0), reads_per_second=2)
    feeder = chronysock.RtcFeeder(rtc, threading.Lock(), path=path)

    offset = feeder.feed()

    _sec, _usec, sent, *_rest, magic = chronysock.SOCK_SAMPLE.unpack(sock.recv(64))
    assert sent == offset
    assert magic == chronysock.SOCK_MAGIC


def test_a_missing_socket_is_warned_about_once(tmp_path, caplog):
    rtc = TickingRtc(datetime.datetime.now(UTC).replace(microsecond=0), reads_per_second=2)
    feeder = chronysock.RtcFeeder(rtc, threading.Lock(), path=tmp_path / "missing.sock")
    caplog.set_level(logging.INFO)

    for _ in range(2):
        try:
            feeder.feed()
        except OSError as e:
            feeder._failed(e)

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "Can't feed the RTC to chrony" in warnings[0].getMessage()


class WallClockRtc(PowerManager):
    """An RTC that follows the system clock, counting its reads."""

    def __init__(self):
        super().__init__()
        self.reads = 0

    def rtc_second(self) -> int:
        self.reads += 1
        return int(time.time()) % 60

    @property
    def rtc_datetime(self) -> datetime.datetime:
        return datetime.datetime.fromtimestamp(int(time.time()), UTC)


def test_feeder_sends_one_sample_per_second_and_polls_only_near_the_edge(chrony):
    path, sock = chrony
    rtc = WallClockRtc()
    feeder = chronysock.RtcFeeder(rtc, threading.Lock(), path=path)
    feeder.start()
    samples = [sock.recv(64) for _ in range(4)]
    feeder.stop()
    feeder.join(2)

    offsets = [chronysock.SOCK_SAMPLE.unpack(sample)[2] for sample in samples]
    assert all(abs(offset) < 0.05 for offset in offsets)  # this RTC is the system clock
    # the first edge may take a second of polling; the next three only the window before the edge
    assert rtc.reads < 1 / chronysock.POLL_S + 3 * (chronysock.LEAD_S / chronysock.POLL_S + 10)
