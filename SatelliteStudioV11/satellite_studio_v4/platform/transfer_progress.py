"""Timing for the transfer list. Uses only bytes actually received."""
from collections import deque
from math import ceil


ACTIVE_STATES = {'Queued', 'Requesting', 'Pending', 'Downloading', 'Paused', 'Queue paused', 'Verifying'}


def duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f'{hours}:{minutes:02}:{seconds:02}'
    return f'{minutes}:{seconds:02}'


class TransferTiming:
    def __init__(self, now):
        self.start = now
        self.finish = None
        self.samples = deque()

    def describe(self, status, received, total, now, korean):
        if status not in ACTIVE_STATES:
            if self.finish is None:
                self.finish = now
            return duration(self.finish - self.start)
        if self.finish is not None:
            self.start = now
            self.finish = None
            self.samples.clear()
        elapsed = duration(now - self.start)
        label = f'경과 {elapsed}' if korean else f'Elapsed {elapsed}'
        if status != 'Downloading':
            self.samples.clear()
            return label
        if self.samples and received < self.samples[-1][1]:
            self.samples.clear()
        if not self.samples or now - self.samples[-1][0] >= .2:
            self.samples.append((now, received))
        while len(self.samples) > 1 and now - self.samples[0][0] > 5:
            self.samples.popleft()
        oldest_time, oldest_bytes = self.samples[0]
        interval = now - oldest_time
        if interval < 1 or received <= oldest_bytes:
            return label
        rate = (received - oldest_bytes) / interval
        label += f' · {rate / 1048576:.1f} MiB/s'
        if total > received:
            remaining = duration(ceil((total - received) / rate))
            label += f' · 약 {remaining} 남음' if korean else f' · ~{remaining} left'
        return label
