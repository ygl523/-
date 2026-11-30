"""Bounded, non-actuating background I/O for the motor control process.

Neither worker has access to motors. Disk delays may lose audit records or
skip intermediate dashboard snapshots, but can never queue motion commands.
"""
from collections import deque
from copy import deepcopy
import json
import os
import threading
import time


class AsyncAudit:
    def __init__(self, path=None, *, stream=None, capacity=8192, reserve=512):
        self.stream = stream if stream is not None else path.open('a', encoding='utf-8')
        if stream is None:
            os.chmod(path, 0o600)
        self.capacity, self.reserve = capacity, min(reserve, capacity)
        self.lock = threading.Lock()
        self.pending = deque()
        self.stopping = threading.Event()
        self.accepting = True
        self.counters = dict(written=0, dropped_frames=0, dropped_events=0,
                             write_failures=0, last_error=None, max_write_s=0.)
        self.thread = threading.Thread(target=self._run, name='arm-audit', daemon=True)
        self.thread.start()

    def __call__(self, event):
        # Freeze caller-owned dictionaries before returning; serialize in worker.
        record = {'timestamp_unix': time.time(), **deepcopy(event)}
        frame = event.get('event') == 'can_write'
        with self.lock:
            limit = self.capacity-self.reserve if frame else self.capacity
            if not self.accepting or len(self.pending) >= limit:
                self.counters['dropped_frames' if frame else 'dropped_events'] += 1
                return
            self.pending.append(record)

    def status(self):
        with self.lock:
            return {**self.counters, 'queued': len(self.pending), 'capacity': self.capacity,
                    'worker_alive': self.thread.is_alive()}

    def _run(self):
        reported = (0, 0)
        try:
            while True:
                self.stopping.wait(.05)
                with self.lock:
                    batch = [self.pending.popleft() for _ in range(min(256, len(self.pending)))]
                    dropped = (self.counters['dropped_frames'], self.counters['dropped_events'])
                    finished = self.stopping.is_set() and not self.pending
                if dropped != reported:
                    batch.append({'timestamp_unix': time.time(), 'event': 'audit_overflow',
                                  'dropped_frames': dropped[0], 'dropped_events': dropped[1]})
                if batch:
                    began = time.monotonic()
                    try:
                        self.stream.write(''.join(json.dumps(e, ensure_ascii=False, allow_nan=False)+'\n' for e in batch))
                        self.stream.flush()
                    except Exception as exc:
                        with self.lock:
                            self.counters['write_failures'] += len(batch)
                            self.counters['last_error'] = str(exc)
                    else:
                        reported = dropped
                        with self.lock:
                            self.counters['written'] += len(batch)
                    finally:
                        with self.lock:
                            self.counters['max_write_s'] = max(self.counters['max_write_s'], time.monotonic()-began)
                if finished:
                    break
        finally:
            self.stream.close()

    def close(self, timeout=2.):
        with self.lock:
            self.accepting = False
        self.stopping.set()
        self.thread.join(timeout)
        return not self.thread.is_alive()


class LatestWriter:
    """At most one pending immutable snapshot, with its original sample clocks."""
    def __init__(self, write):
        self.write = write
        self.condition = threading.Condition()
        self.pending = None
        self.stopping = False
        self.counters = dict(written=0, replaced=0, write_failures=0, last_error=None, max_write_s=0.)
        self.thread = threading.Thread(target=self._run, name='arm-telemetry', daemon=True)
        self.thread.start()

    def submit(self, payload):
        with self.condition:
            if self.stopping:
                return
            self.counters['replaced'] += self.pending is not None
            self.pending = payload
            self.condition.notify()

    def status(self):
        with self.condition:
            return {**self.counters, 'queued': int(self.pending is not None),
                    'worker_alive': self.thread.is_alive()}

    def _run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.pending is not None or self.stopping)
                if self.pending is None:
                    return
                payload, self.pending = self.pending, None
            began = time.monotonic()
            try:
                self.write(payload)
            except Exception as exc:
                with self.condition:
                    self.counters['write_failures'] += 1
                    self.counters['last_error'] = str(exc)
            else:
                with self.condition:
                    self.counters['written'] += 1
            finally:
                with self.condition:
                    self.counters['max_write_s'] = max(self.counters['max_write_s'], time.monotonic()-began)

    def close(self, timeout=2.):
        with self.condition:
            self.stopping = True
            self.condition.notify()
        self.thread.join(timeout)
        return not self.thread.is_alive()


def run_control_loop(engine, stop, on_closed, period=.02):
    """Fixed cadence, skipping missed slots instead of catch-up command bursts."""
    due = time.monotonic()
    while not stop.is_set():
        engine.tick()
        if engine.closed:
            on_closed()
            return
        due += period
        now = time.monotonic()
        if due < now:
            due = now+period
        stop.wait(max(0., due-now))
