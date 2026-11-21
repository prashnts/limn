'''Boop: a few quick taps on the head in LIT's force stream.

A tap is a short excursion from the baseline: past tap_g at its peak, over on_g for min_s to max_s.
A boop is a burst of two or more, each starting at most gap_s after the one before, with quiet_s of
quiet before the first and after the last (one tap alone is none, nor hands on the head: presses).
Taps read negative with the head in the air (2026-11-21: 27-249 g, 55-140 ms over 8 g; the user's
boops: bursts of 2-6, 0.21-0.55 s apart); sign -1 takes only those, 0 either sign. Rate-free: LIT
streams 25/s, 100/s while it logs.
A tap on the moving gantry rebounds the other way (+20..+49 g after -65..-121, 2026-11-21): a smaller
excursion starting within ring_s of a tap's end is that tap's, not one of its own.'''
from collections import deque


class Boop:
    def __init__(self, tap_g=25.0, on_g=8.0, quiet_g=15.0, min_s=0.02, max_s=0.25, gap_s=0.6,
                 quiet_s=0.5, tau_s=0.5, sign=0, ring_s=0.05, ring_frac=0.8):
        self.tap_g, self.on_g, self.quiet_g = tap_g, on_g, quiet_g
        self.ring_s, self.ring_frac = ring_s, ring_frac
        self.min_s, self.max_s, self.gap_s, self.quiet_s = min_s, max_s, gap_s, quiet_s
        self.tau_s, self.sign = tau_s, sign
        self.base = None
        self.t = None
        self.cur = None             # the excursion going on: [start, peak]
        self.events = deque(maxlen=12)   # [start, end, peak, tap]: excursions, newest last
        self.peak = 0.0             # the last boop's harder tap, g

    def _size(self, d):
        return -d if self.sign < 0 else (d if self.sign > 0 else abs(d))

    def feed(self, t, g):
        '''One sample (s, g) -> True when a boop is complete (quiet_s after its second tap).'''
        if self.base is None:
            self.base, self.t = g, t
            return False
        dt, self.t = max(0.0, t - self.t), t
        d = g - self.base
        size = self._size(d)
        if self.cur is None:
            if size > self.on_g or abs(d) > self.quiet_g:
                self.cur = [t, size]
            else:
                self.base += (g - self.base) * min(1.0, dt / self.tau_s)
        elif size > self.on_g or abs(d) > self.quiet_g:
            self.cur[1] = max(self.cur[1], size)
            if t - self.cur[0] > self.max_s:        # a press, not a tap: the new level is the baseline
                self.events.append([self.cur[0], t, self.cur[1], False])
                self.cur, self.base = None, g
        else:
            start, peak = self.cur
            self.cur = None
            last = self.events[-1] if self.events else None
            if last and last[3] and start - last[1] <= self.ring_s and peak < self.ring_frac * last[2]:
                last[1] = t             # the tap's rebound (the other way, smaller): part of it
                return self._done(t)
            tap = self.min_s <= t - start <= self.max_s and peak >= self.tap_g
            self.events.append([start, t, peak, tap])
        return self._done(t)

    def _done(self, t):
        if self.cur is not None or not self.events:
            return False
        ev = list(self.events)
        if not ev[-1][3] or t - ev[-1][1] < self.quiet_s:
            return False
        k = len(ev) - 1                 # the burst: taps back from the last, each close after the one before
        while k > 0 and ev[k - 1][3] and ev[k][0] - ev[k - 1][0] <= self.gap_s:
            k -= 1
        burst = ev[k:]
        before = ev[k - 1] if k > 0 else None
        self.events.clear()
        if len(burst) < 2 or (before and burst[0][0] - before[1] < self.quiet_s):
            return False
        self.peak = max(e[2] for e in burst)
        return True
