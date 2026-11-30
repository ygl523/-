"""Observe timing without changing motion, freshness limits or fault recovery."""
from collections import deque
import threading
import time
from feedback_clock import sample_age


def attach_feedback_diagnostics(engine):
    if getattr(engine, "feedback_diagnostics", None) is not None:
        return engine.feedback_diagnostics
    lock = threading.Lock()
    pending = deque(maxlen=128)
    stats = {"tick_count": 0, "max_tick_gap_s": 0.0, "max_tick_duration_s": 0.0,
             "loop_gaps_over_200ms": 0, "sample_rejections": 0,
             "clock_steps_over_50ms": 0, "channels": {}}
    timing = {"previous_tick": None, "offset": time.time() - time.monotonic()}
    original_tick, original_sample, original_state = engine.tick, engine._sample, engine.state
    raw = getattr(engine.driver, "driver", engine.driver)
    stats['phases'] = {}

    def timed_phase(name, operation):
        def measured(*args, **kwargs):
            began = time.monotonic()
            try:
                return operation(*args, **kwargs)
            finally:
                duration = time.monotonic()-began
                with lock:
                    phase = stats['phases'].setdefault(name, {'calls': 0, 'max_duration_s': 0.})
                    phase['calls'] += 1
                    phase['max_duration_s'] = max(phase['max_duration_s'], duration)
                if duration > .1:
                    enqueue({'event': 'control_phase_slow', 'phase': name, 'duration_s': duration})
        return measured

    def enqueue(event):
        with lock:
            pending.append({"observed_unix": time.time(), **event})

    for name in ('poll', 'publish'):
        setattr(engine.driver, name, timed_phase(name, getattr(engine.driver, name)))
    engine._send_targets = timed_phase('send_targets', engine._send_targets)

    for dispatcher in getattr(raw, "dispatchers", ()):
        observer, channel = dispatcher.observer, dispatcher.channel
        with lock:
            stats["channels"][channel] = {"frames": 0, "last_receive_monotonic": None,
                                           "max_delivery_gap_s": 0.0, "max_kernel_age_s": 0.0,
                                           "min_kernel_age_s": None, "future_frames": 0}
        def receive(message, observer=observer, channel=channel):
            mono, wall = time.monotonic(), time.time()
            age = wall - message.timestamp
            with lock:
                channel_stats = stats["channels"][channel]
                previous = channel_stats["last_receive_monotonic"]
                gap = mono - previous if previous is not None else 0
                channel_stats["frames"] += 1
                channel_stats["last_receive_monotonic"] = mono
                channel_stats["max_delivery_gap_s"] = max(channel_stats["max_delivery_gap_s"], gap)
                channel_stats["max_kernel_age_s"] = max(channel_stats["max_kernel_age_s"], age)
                minimum = channel_stats["min_kernel_age_s"]
                channel_stats["min_kernel_age_s"] = age if minimum is None else min(minimum, age)
                channel_stats["future_frames"] += age < 0
            if gap > .2 or age < 0 or age > .5:
                enqueue({"event": "feedback_delivery_timing", "channel": channel,
                         "id": message.arbitration_id, "delivery_gap_s": gap, "kernel_age_s": age})
            return observer(message)
        dispatcher.observer = receive

    def sample(name, now=None):
        try:
            return original_sample(name, now)
        except ValueError as exc:
            current = engine.driver.snapshot().get(name, {})
            wall = time.time() if now is None else now
            with lock:
                stats["sample_rejections"] += 1
            context = getattr(exc, "feedback_context", {"joint": name, "checked_unix": wall,
                     "position_age_s": sample_age(current, wall=wall) if "timestamp_unix" in current else None,
                     "enabled_age_s": sample_age(current, 'enabled', wall=wall) if "enabled_timestamp_unix" in current else None,
                     "sample": current, "context_is_after_rejection": True})
            enqueue({"event": "feedback_sample_rejected", "error": str(exc), **context})
            raise

    def tick():
        mono, wall = time.monotonic(), time.time()
        previous = timing["previous_tick"]
        gap = mono-previous if previous is not None else 0
        offset_delta = wall-mono-timing["offset"]
        timing.update(previous_tick=mono, offset=wall-mono)
        with lock:
            stats["tick_count"] += 1
            stats["max_tick_gap_s"] = max(stats["max_tick_gap_s"], gap)
            stats["loop_gaps_over_200ms"] += gap > .2
            stats["clock_steps_over_50ms"] += abs(offset_delta) > .05
        if gap > .2 or abs(offset_delta) > .05:
            enqueue({"event": "control_loop_timing", "tick_gap_s": gap,
                     "wall_clock_step_s": offset_delta, "enabled": sorted(engine.enabled)})
        try:
            return original_tick()
        finally:
            duration = time.monotonic()-mono
            with lock:
                stats["max_tick_duration_s"] = max(stats["max_tick_duration_s"], duration)
            if duration > .2:
                enqueue({"event": "control_tick_slow", "duration_s": duration})
            # The production audit sink only enqueues bounded memory records;
            # its worker serializes and flushes without holding control locks.
            with lock:
                events = list(pending)
                pending.clear()
            for event in events:
                engine.audit(event)

    def state():
        result = original_state()
        with lock:
            result["feedback_diagnostics"] = {**stats, "channels": {n: dict(v) for n,v in stats["channels"].items()},
                                             'phases': {n: dict(v) for n,v in stats['phases'].items()}}
        if hasattr(engine.audit, 'status'):
            result['feedback_diagnostics']['audit_io'] = engine.audit.status()
        if getattr(raw, 'publisher', None) is not None:
            result['feedback_diagnostics']['telemetry_io'] = raw.publisher.status()
        return result

    engine._sample, engine.tick, engine.state = sample, tick, state
    engine.feedback_diagnostics = stats
    return stats
