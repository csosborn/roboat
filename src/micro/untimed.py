"""Holds records made before the GPS has given the board the time.

The board has no clock of its own, so until the GPS's first fix its records
carry no utc_ms, and the telemetry log (and InfluxDB) can't file them. After a
cold start that's the first minute or more (2 min 14 s on 2026-11-10): the
boot event, the load output coming on, the LiPo starting to charge. Those are
exactly the minutes a dawn wake wants on record.

So they're held here in RAM, encoded and stamped with ticks_ms. Once the clock
knows the time, release() stamps each with UTC by counting back from now, for
the telemetry log to store as usual. RAM is limited, so past LIMIT_BYTES the
oldest non-event records go first.

Only records the Pi might not have had belong here. One the Pi received
reached InfluxDB live, stamped with the Pi's arrival time; storing it too
would add a second point at a slightly different time. The RP2040 can't
always tell, in either direction:
- After a reset, the Pi's first heartbeat comes up to 2 s after the boot
  event. So every record is held at least HOLD_MS, even once the time is
  known, and delivered() forgets those the Pi's first heartbeat shows it heard.
- A power cut takes the Pi down at once, but the heartbeat timeout notices only
  10 s later, and the event reporting the cut comes in between. So a record
  made while the Pi seemed to be listening is held too ("live"). heard() forgets
  it once a heartbeat comes HEARD_AFTER_MS after it, and if none does, it's
  released like the rest once LIVE_HOLD_MS old.
"""
import json
import time

# About 8 snapshots of all sources while the Pi is away: 8 minutes.
LIMIT_BYTES = 12288
# The Pi's monitor heartbeats every 2 s, so a record made this long before the
# Pi was first heard reached it live.
HOLD_MS = 3000
# A heartbeat this long after a record shows the Pi was still up to receive it
# (a long line takes about 90 ms to send).
HEARD_AFTER_MS = 500
# Longer than the 10 s heartbeat timeout: a Pi still up has been heard by then.
LIVE_HOLD_MS = 12000


class Untimed:

    def __init__(self, limit_bytes=LIMIT_BYTES):
        self.limit_ = limit_bytes
        self.held_ = []        # (ticks_ms, encoded record, is_event, live), oldest first
        self.bytes_ = 0
        self.dropped = 0       # records lost for want of room

    @property
    def held(self):
        return len(self.held_)

    def hold(self, message, now_ms, live=False):
        """live: the Pi seemed to be listening, so it may have had this one."""
        line = json.dumps(message)
        self.held_.append((now_ms, line, "event" in message, live))
        self.bytes_ += len(line)
        while self.bytes_ > self.limit_ and self.held_:
            victim = 0
            for i, h in enumerate(self.held_):
                if not h[2]:
                    victim = i
                    break
            self.bytes_ -= len(self.held_.pop(victim)[1])
            self.dropped += 1

    def delivered(self, now_ms):
        """The Pi has just been heard again: forgets the records it was listening for."""
        self._keep(lambda h: time.ticks_diff(now_ms, h[0]) > HOLD_MS)

    def heard(self, now_ms):
        """A heartbeat: forgets the live records it shows the Pi received."""
        if self.held_:
            self._keep(lambda h: not h[3] or time.ticks_diff(now_ms, h[0]) < HEARD_AFTER_MS)

    def release(self, utc_now_ms, now_ms):
        """The records held at least HOLD_MS, oldest first, each given its utc_ms.

        They're forgotten here. utc_now_ms is the clock's UTC at now_ms; pass None
        while the time is unknown, which releases nothing.
        """
        if utc_now_ms is None or not self.held_:
            return []
        out = []
        for ticks, line, _, live in self.held_:
            if time.ticks_diff(now_ms, ticks) < (LIVE_HOLD_MS if live else HOLD_MS):
                break   # keep the order: nothing newer goes first
            message = json.loads(line)
            message["utc_ms"] = utc_now_ms + time.ticks_diff(ticks, now_ms)
            out.append(message)
        if out:
            self.held_ = self.held_[len(out):]
            self.bytes_ = sum(len(h[1]) for h in self.held_)
        return out

    def _keep(self, wanted):
        self.held_ = [h for h in self.held_ if wanted(h)]
        self.bytes_ = sum(len(h[1]) for h in self.held_)
