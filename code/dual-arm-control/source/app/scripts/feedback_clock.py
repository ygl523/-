"""Feedback timing on this host; wall timestamps remain available for audit."""
import time


def sample_age(sample, field='position', *, wall=None, mono=None):
    wall = time.time() if wall is None else wall
    mono = time.monotonic() if mono is None else mono
    stamp = sample.get(field+'_timestamp_monotonic')
    if stamp is not None:
        return mono-stamp
    return wall-sample.get(field+'_timestamp_unix', sample.get('timestamp_unix', 0) if field=='position' else 0)


def sample_stamp(sample, field='position'):
    return sample.get(field+'_timestamp_monotonic',
                      sample.get(field+'_timestamp_unix', sample.get('timestamp_unix', 0)))


def hand_age(sample, field='sample', *, wall=None, mono=None):
    wall = time.time() if wall is None else wall
    mono = time.monotonic() if mono is None else mono
    if field+'_monotonic' in sample:
        return mono-sample[field+'_monotonic']
    return wall-sample.get(field+'_unix', sample.get('sample_unix', 0))


def hand_stamp(sample):
    return sample.get('sample_monotonic', sample.get('sample_unix', 0))
